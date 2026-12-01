"""The receipt and invoice layout generator through the real reader, the item engine and Record (specs/pdf-table-engine-receipts/test-contract.md SC-166, SC-168; FR-174, FR-177).

Every one of the seeded files (`receipt_engine_generator.CASES`: POS slips, online orders, dining orders, fuel receipts and files of 1 to 3 invoices, some of two
receipts or of two pages) is written with `make_pdf`, read by the real PDF reader and recorded through the real services with the contract's `local_model` stubs.
The stubs are drawn from the case's own inputs: the classification, the merchant, each item row's description citing its printed line, the card or cash tender the
print shows and, for an invoice, its keys and goods lines; they give no item amount, quantity or unit price, no summary amount and no tax line, so every amount comes
from the print. Every expected value comes from the generator's inputs (`evals/receipt_pdf_layouts.py`), never from the engine: each item's description, line total,
quantity, unit price (and its printed text when it is not whole cents), code, tax-code mark and weight; the summary charge items, worked-out line totals and money-off
rows with their notes; the subtotal, order discount, tax and its per-code lines, tip, gratuity and total the print gives; the tenders; an invoice's lines, amounts,
payments and balance due; and where a file splits. A miss prints the seed, the case index and the layout choices.

`generator_only` tests need no store and no model: they read each file and compare the engine's item rows with the expected rows. The `diagnose` tests run
`scripts/statement_diagnose.py <pdf> receipt` as a subprocess with `-I` (SC-168).
"""

from collections import Counter
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from evals import receipt_pdf_layouts as layouts
from home_manager.documents import extraction
from home_manager.finance import receipt_tables
import pdf_import_fixtures as fx
import receipt_engine_fixtures as rf
import receipt_engine_generator as gen
from test_extraction import MISSING
from test_invoice_engine import SPLIT_NOTE, InvoiceRun, records_of
from test_pdf import make_pdf, pdf_store  # noqa: F401
from test_receipt_engine_record import (  # noqa: F401 - no_network is the autouse C-net fixture
    SPLIT_REASON,
    ReceiptRun,
    no_network,
    scoped,
    started,
    started_as,
)

# Engine defects the generator found are listed here as strict expected failures until the engine is fixed (none now). Each such case is still judged in full, so
# it fails loudly once the engine is fixed.
WHOLE_NUMBER_MARK = ("the item engine reads no row whose whole-number amount (a currency with no decimals) has a tax-code mark apart: `charge_tables.cells_of`, shared with the bill "
                     "reader, takes an integer as a cell only when it stands alone in its run, so `601 T` is no amount (FR-151 and OD-9 name each alone); see the SL-10 handoff")
ESCALATED_RECORD = {index: WHOLE_NUMBER_MARK for index in (19, 26, 33, 89, 105, 115)}
ESCALATED_ROWS = dict(ESCALATED_RECORD)


def escalated(index, table):
    return [pytest.mark.xfail(strict=True, reason=table[index])] if index in table else []


CASES = [pytest.param(index, marks=escalated(index, ESCALATED_RECORD), id=f"case{index}") for index in range(gen.CASES)]
ROW_CASES = [pytest.param(index, marks=escalated(index, ESCALATED_ROWS), id=f"case{index}") for index in range(gen.CASES)]
CATEGORIES = {"grocery": "groceries", "general": "electronics", "dining": "dining", "fuel": "transportation"}


def context(case, index, seed=gen.SEED):
    return f"seed {seed} case {index}: layout {case.choices}"


def collapse(text):
    return " ".join(text.replace("|", " ").split())


def currency_of(case):
    return "JPY" if case.choices["currency"] == "JPY" else None


def read(case, folder):
    result = fx.read_pdf(folder, case.pages)
    assert [page.method for page in result.pages] == ["embedded_text"] * len(case.pages)
    return result


# --- generator_only: the engine's item rows against the generator's items ------------------------------------------------------------------------

def expected_rows(case):
    """Every item row of every receipt or invoice as the engine should read its cells: (label, code, mark), the summary charges not among them (they are anchors)."""
    return Counter((item["label"], item["code"], item["mark"]) for doc in case.documents for item in doc["items"] if item["row"])


def engine_rows(items):
    return Counter((row.label.strip(), row.code, row.mark) for table in items.reading.tables for row in table.rows)


@pytest.mark.parametrize("index", ROW_CASES)
def test_generator_only_case_engine_rows_are_exact(index, tmp_path):
    case = gen.layout(index)
    where = context(case, index)
    items = receipt_tables.read(read(case, tmp_path), currency_of(case))
    got, wanted = engine_rows(items), expected_rows(case)
    assert got == wanted, f"{where}: missing {wanted - got}, extra {got - wanted}"
    assert not items.reading.unplaced, f"{where}: unplaced {[line.text for line in items.reading.unplaced]}"
    assert not items.reading.other_tables, f"{where}: other tables {[table.id for table in items.reading.other_tables]}"
    assert sorted(guess.kind for guess in items.guesses) == sorted(kind for doc in case.documents for kind in doc["guesses"]), where


# --- Record: every file through the real services ------------------------------------------------------------------------------------------------

def pages_of(run, doc):
    """The ids of the evidence lines of a document's pages."""
    pages = range(doc["first_page"] + 1, doc["first_page"] + doc["pages"] + 1)
    return {line.id for line in run.lines if extraction.line_page(line.id) in pages}


class Generated(ReceiptRun):
    """One generated receipt file, read and then extracted through the real services; every answer of the model double is drawn from the case's inputs."""

    def amount_value(self, minor, label, jpy=False):
        """A printed amount cited where it is printed: the label's line when it holds the amount, else the label's line and every line that holds the amount (a column
        of amounts the reader sets apart from their labels)."""
        text = layouts.plain(minor, jpy)
        holding = [line for line in self.pool if re.search(rf"(?<![\d.]){re.escape(text)}(?![\d.%])", line.text)]
        first = self.nth(label)
        cited = [{"line_id": first.id, "quote": first.text}] if first in holding else [{"line_id": first.id, "quote": first.text},
                                                                                      *({"line_id": line.id, "quote": text} for line in holding[:4])]
        return {"value": text, "status": "proposed", "evidence": cited}

    def receipt_answers(self, doc):
        """The double for one receipt: the classification, the merchant, a description for every item row citing its printed line, the tenders the print shows and the
        currency; no amount, no quantity, no unit price, no summary amount and no tax line."""
        items = [self.item(item["description"], item["cite"]) for item in doc["items"] if not item["charge"]]
        summary = {}
        if doc["jpy"]:
            summary["currency"] = {"value": "JPY", "status": "proposed", "evidence": self.at("Currency JPY", quote="JPY")}
        if doc["kind"] == "dining":  # A dining receipt's tip and total are the model's reading of its printed lines (OD-12).
            for name in ("total", "tip", "gratuity"):
                if name == "total" or doc[name] is not None:
                    summary[name] = self.amount_value(doc[name], doc["labels"][name], doc["jpy"])
        tenders = [{"tender_type": tender["type"], "amount": None, "last_four": tender["four"], "evidence": self.at(tender["label"])} for tender in doc["tenders"]]
        if tenders:
            summary["tenders"] = tenders
        self.stub(doc["receipt_kind"], doc["merchant"], items, summary, final=len(doc["items"]), category=CATEGORIES[doc["receipt_kind"]])

    def answer(self, case):
        """The contract's `local_model` by schema, one answer per receipt in file order (a file of two is classified as a whole, then each part, and the split is the
        page where the second begins)."""
        if len(case.documents) == 1:
            self.receipt_answers(case.documents[0])
            if len(case.pages) > 1:  # A file of more than one page is asked where each receipt starts: the model says none after the first.
                self.local_model["by_schema"]["ReceiptStarts"] = [{"starts": []}]
            return
        replies = {}
        for doc in case.documents:
            answers = scoped(self, lambda doc=doc: self.receipt_answers(doc), pages_of(self, doc))
            for name, entries in answers.items():
                replies.setdefault(name, []).extend(entries)
        replies["Classification"].insert(0, replies["Classification"][0])  # The file's own classification comes first.
        start = next(line for line in self.lines if extraction.line_page(line.id) == case.documents[1]["first_page"] + 1)
        replies["ReceiptStarts"] = [{"starts": [{"line_id": start.id, "quote": start.text}]}]
        self.local_model["by_schema"] = replies
        self.before = len(self.local_model["requests"])


def receipt_records(run):
    """The records of the run's receipts, in file order."""
    from home_manager.finance.ledger import Ledger
    ledger = Ledger(run.store)
    if run.run["publication"].get("segments"):
        return [ledger.record("receipt", part["id"]) for part in run.run["publication"]["segments"]]
    return [run.record]


def expected_items(doc):
    """The recorded items in order: the goods rows (and the money off and side rows among them) as printed, then the summary charge."""
    return [item for item in doc["items"] if not item["charge"]] + [item for item in doc["items"] if item["charge"]]


def weight_of(item):
    """A recorded item's printed weight as (weight, unit, price per weight), or None."""
    details = item["details"] or {}
    if "weight" not in details:
        return None
    return details["weight"]["text"], details["weight"]["unit"], details["price_per_weight"]["text"]


def assert_receipt(case, doc, record, where, count):
    items = expected_items(doc)
    assert [(item["description"], item["line_total_minor"]) for item in record["items"]] == [(item["description"], item["minor"]) for item in items], where
    assert [(item["quantity"], item["unit_price_minor"]) for item in record["items"]] == [(item["quantity"], item["unit_minor"]) for item in items], where
    assert [((item["details"] or {}).get("unit_price") or {}).get("text") for item in record["items"]] == [item["unit_text"] for item in items], f"{where}: unit text"
    assert [item["product_code"] for item in record["items"]] == [item["code"] for item in items], f"{where}: codes"
    assert [item["tax_code"] for item in record["items"]] == [item["mark"] for item in items], f"{where}: marks"
    assert [weight_of(item) for item in record["items"]] == [item["weight"] for item in items], f"{where}: weights"
    assert [bool((item["details"] or {}).get("summary_charge")) for item in record["items"]] == [item["charge"] for item in items], f"{where}: summary charge"
    assert [bool((item["details"] or {}).get("line_total_worked_out")) for item in record["items"]] == [item["worked"] for item in items], f"{where}: worked out"
    assert (record["subtotal_minor"], record["discount_minor"], record["tax_minor"], record["total_minor"]) == (
        doc["goods"], doc["discount"], doc["tax"], doc["total"]), where  # A subtotal that isn't printed is the items' sum.
    assert (record["tip_minor"] if doc["gratuity"] is None else None) == doc["tip"], f"{where}: tip"
    assert ((record["details"] or {}).get("gratuity") or {}).get("minor") == doc["gratuity"], f"{where}: gratuity"
    assert [(line["code"], line["amount_minor"]) for line in record["tax_lines"]] == doc["tax_lines"], f"{where}: tax lines"
    assert [(entry["tender_type"], entry["minor"], entry["last_four"]) for entry in (record["details"] or {}).get("tenders", [])] == [
        (tender["type"], tender["minor"], tender["four"]) for tender in doc["tenders"]], f"{where}: tenders"
    notes = (record["details"] or {}).get("notes", [])
    for fact in doc["notes"]:
        assert [note for note in notes if fact in note], f"{where}: no note holds {fact!r}: {notes}"
    assert [note for note in notes if "wasn't placed in any column" in note] == [], f"{where}: unplaced {notes}"
    assert sorted(guess["kind"] for guess in (record["details"] or {}).get("guesses", [])) == sorted(doc["guesses"]), f"{where}: guesses"
    assert record["currency"] == ("JPY" if doc["jpy"] else "USD"), where
    assert record["issues"] == ([SPLIT_REASON] if count > 1 else []), f"{where}: {record['issues']}"
    assert record["review_status"] == ("needs_review" if count > 1 else "verified"), where


class GeneratedInvoice(InvoiceRun):
    """One generated invoice file, read and then extracted through the real services; the answers are drawn from the case's inputs."""

    def answer(self, case):
        """The contract's `local_model` by schema, one answer per invoice in file order: the file's classification, then each part's, each part's summary (its printed
        keys; no amount) and the goods lines of each run of the part (no quantity or unit price; the engine adds shipping, the discount and tax from their anchors)."""
        classes, summaries, lines = [], [], []
        for doc in case.documents:
            self.page = doc["first_page"] + 1
            provider = self.printed(doc["merchant"], doc["merchant"])
            summary = {name: MISSING for name in extraction.HEADERS["bill"]}
            summary.update(provider=provider, invoice_number=self.printed(doc["number"], "Invoice Number"),
                           issue_date={**self.printed(doc["issued"], "Invoice Date"), "evidence": self.cite("Invoice Date", doc["issued_text"])},
                           due_date={**self.printed(doc["due"], "Due Date"), "evidence": self.cite("Due Date", doc["due_text"])}, bill_to=self.printed("Example Household", "Bill To"),
                           currency={"value": "USD", "status": "proposed", "evidence": self.cite("This invoice", "US dollars")})
            summaries.append(summary)
            classes.append({"document_type": "bill", "evidence": self.cite(doc["merchant"]), "issuer": provider, "document_date": MISSING, "bill_kind": "general",
                            "bill_kind_evidence": []})
            entries = [self.entry(item["description"], item["cite"], layouts.plain(item["minor"])) for item in doc["items"] if item["row"]]
            lines += [{"line_items": [entry for entry in entries if entry["evidence"][0]["line_id"] in ids]} for _, ids in self.runs([doc["first_page"] + 1])]
        self.page = None
        self.local_model["by_schema"] = {"Classification": [classes[0], *classes] if len(classes) > 1 else classes, "BillSummary": summaries, "BillLines": lines}
        self.questions = sum(len(replied) for replied in self.local_model["by_schema"].values())
        self.before = len(self.local_model["requests"])


PARTLY_PAID = "This invoice is partially paid. Review its deposits and remaining payment together before counting; split-payment matching is not automatic."


def assert_invoice(doc, record, where, count):
    invoice = record["invoice"]
    assert invoice is not None and invoice["number"] == doc["number"] and record["bill_kind"] == "general", where
    lines = [(item["description"], item["line_total_minor"], item["line_kind"], item["quantity"], item["unit_price_minor"]) for item in record["items"]]
    assert lines == [(item["description"], item["minor"], item["kind"], item["quantity"], item["unit_minor"]) for item in doc["items"]], f"{where}: lines"
    assert [((item["details"] or {}).get("unit_price") or {}).get("text") for item in record["items"]] == [item["unit_text"] for item in doc["items"]], f"{where}: unit text"
    assert (invoice["total_minor"], invoice["subtotal_minor"], invoice["tax_minor"], invoice["payments_received_minor"], invoice["balance_due_minor"]) == (
        doc["total"], doc["subtotal"], doc["tax"], doc["paid"], doc["balance"]), f"{where}: invoice amounts"
    assert (record["total_minor"], record["amount_due_minor"]) == (doc["total"], doc["balance"]), where
    assert sum(item["line_total_minor"] for item in record["items"]) == doc["total"], f"{where}: lines make the total"
    held = doc["paid"] not in (0, doc["total"])  # A partly paid invoice waits in To check: its deposits and the rest are matched together (FR-168).
    assert record["issues"] == ([PARTLY_PAID] if held else []) and record["review_status"] == ("needs_review" if held else "verified"), (
        f"{where}: {record['review_status']} {record['issues']}")
    notes = (record["details"] or {}).get("notes", [])
    assert (SPLIT_NOTE in notes) == (count > 1), f"{where}: {notes}"


@pytest.mark.parametrize("index", CASES)
def test_invoice_file_is_recorded_exactly_through_the_real_services(index, pdf_store, local_model):
    case = gen.layout(index)
    if case.choices["kind"] != "invoice":
        pytest.skip("a receipt file is recorded by the receipt test")
    where = context(case, index)
    run = started(pdf_store, local_model, case.pages, name=f"generated-{index}.pdf")
    run.__class__ = GeneratedInvoice
    run.answer(case)
    run.extract()
    found = records_of(run)
    assert [segment for segment, _, _ in found] == list(range(len(case.documents))), f"{where}: {len(found)} records for {len(case.documents)} invoices"
    for doc, (_, _, record) in zip(case.documents, found):
        assert_invoice(doc, record, f"{where} invoice {doc['number']}", len(case.documents))
    asked = run.asked()
    assert asked.count("Classification") == (1 if len(case.documents) == 1 else len(case.documents) + 1) and asked.count("BillSummary") == len(case.documents), where
    with run.store.connection() as db:
        assert {tuple(row) for row in db.execute("SELECT typeof(total_minor),currency,document_kind FROM receipts WHERE blob_hash=?",
                                                 (run.service.get(run.parse_id)["blob_hash"],))} == {("integer", "USD", "bill")}, where
    from conftest import assert_ledger_healthy
    assert_ledger_healthy(run.store)


def done(run):
    """What every record test ends with: C-money (in the file's currency), C-no-anchoring-notes and C-ledger."""
    from conftest import assert_ledger_healthy
    from test_receipt_engine_record import not_anchoring
    for record in receipt_records(run):
        with run.store.connection() as db:
            row = db.execute("SELECT typeof(subtotal_minor),typeof(tax_minor),typeof(total_minor) FROM receipts WHERE id=?", (record["id"],)).fetchone()
            assert {*row} <= {"integer", "null"}
            assert {kind for (kind,) in db.execute("SELECT typeof(line_total_minor) FROM receipt_items WHERE receipt_id=?", (record["id"],))} <= {"integer", "null"}
    not_anchoring(run)
    assert_ledger_healthy(run.store)


def recorded(pdf_store, local_model, case, index):
    run = started_as(started(pdf_store, local_model, case.pages, name=f"generated-{index}.pdf"))
    run.__class__ = Generated
    run.answer(case)
    run.extract()
    return run


@pytest.mark.parametrize("index", CASES)
def test_case_is_recorded_exactly_through_the_real_services(index, pdf_store, local_model):
    case = gen.layout(index)
    where = context(case, index)
    if case.choices["kind"] == "invoice":
        pytest.skip("an invoice file is recorded by the invoice test")
    run = recorded(pdf_store, local_model, case, index)
    records = receipt_records(run)
    assert len(records) == len(case.documents), f"{where}: {len(records)} records for {len(case.documents)} receipts"
    for number, (doc, record) in enumerate(zip(case.documents, records)):
        assert_receipt(case, doc, record, f"{where} receipt {number + 1}", len(case.documents))
    done(run)


# --- SC-168: the redacted probe ---------------------------------------------------------------------------------------------------------------

PROBE = Path(__file__).resolve().parents[1] / "scripts" / "statement_diagnose.py"
MONEY = re.compile(r"\d[\d,]*\.\d{2}\b")
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b")
FOLDER = re.compile(r"^temporary folder: (.+)$", re.MULTILINE)
# SC-168's list: the fixtures' words, amounts as printed and in minor units, dates in both forms, invoice numbers, codes and card digits.
FORBIDDEN = ("SYNTH", "MART", "RUFFLES", "LITLE", "VEGET", "WATER", "FILTER", "Regular", "VISA", "SAVINGS", "ACME", "SUPPLY", "Widget", "Install", "labor", "Example",
             "Household", "Shipping", "Invoice Number", "4.29", "41.90", "12.99", "4.19", "15.99", "59.18", "1.01", "1.73", "61.92", "3.00", "12.50", "50.00", "40.00", "100.00",
             "150.00", "10.00", "12.38", "172.38", "25.00", "5.00", "2.06", "32.06", "3.30", "43.30", "429", "4190", "1299", "419", "1599", "5918", "101", "173", "6192", "300",
             "1250", "5000", "4000", "10000", "15000", "1000", "1238", "17238", "2500", "500", "206", "3206", "330", "4330", "10/01/2026", "2026-10-01", "10/31/2026", "2026-10-31",
             "10/08/2026", "2026-10-08", "11/07/2026", "2026-11-07", "10/15/2026", "2026-10-15", "11/14/2026", "2026-11-14", "INV-2041", "INV-2042", "INV-2043", "071057174",
             "211180042", "07200120", "4821")


def probe(path, tmp_path):
    """The `receipt` mode as a subprocess with `-I`; its temporary folders go to a folder of the test's own, so what it leaves behind can be counted. Returns
    (the run, its output less the line naming the temporary folder, the folder it named)."""
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    done = subprocess.run([sys.executable, "-I", str(PROBE), str(path), "receipt"], capture_output=True, text=True, timeout=180, check=False,
                          env={**os.environ, "TMPDIR": str(scratch), "TEMP": str(scratch), "TMP": str(scratch)})
    assert list(scratch.iterdir()) == [], f"the probe left {list(scratch.iterdir())} behind"
    named = FOLDER.search(done.stdout)
    assert done.returncode != 0 or named is not None, "the probe named no temporary folder"
    folder = Path(named.group(1)) if named else None
    assert folder is None or folder.parent == scratch and not folder.exists(), f"the temporary folder {folder} is still there"
    return done, FOLDER.sub("", done.stdout), folder


def written(tmp_path, name, pages):
    path = tmp_path / name
    make_pdf(path, pages)
    return path


def test_diagnose_rc_groc_and_inv_multi_print_counts_and_splits_and_none_of_the_fixtures_words(tmp_path, local_model):
    """SC-168: per page the item tables, roles, counts and the split are printed; no fixture word, amount (as printed or in minor units), date, code or card digit is;
    the temporary folder it named is gone; no model was asked."""
    groc, groc_out, _ = probe(written(tmp_path, "groc.pdf", rf.FIXTURES["RC-GROC"]()), tmp_path)
    multi, multi_out, _ = probe(written(tmp_path, "multi.pdf", rf.FIXTURES["INV-MULTI"]()), tmp_path)
    assert groc.returncode == 0 and multi.returncode == 0, (groc.stderr[-300:], multi.stderr[-300:])
    assert "item tables: 1   rows: 3   joined lines: 2 {'count': 1, 'reference': 1}" in groc_out
    assert "anchors by kind: {'subtotal': 1, 'tax': 2, 'total': 1, 'tender': 2, 'information': 1}   other tables: 0 (0 rows)   after-total lines: 0   unplaced lines: 0" in groc_out
    assert "guesses by kind: none" in groc_out and "roles decided by: sum" in groc_out and "role line_total" in groc_out
    assert "3 invoices: pages 1, 2, 3" in multi_out
    assert multi_out.count("=== Page ") == 3 and multi_out.count("roles decided by: ") == 3
    for name, output in (("RC-GROC", groc_out), ("INV-MULTI", multi_out)):
        assert [text for text in FORBIDDEN if text in output] == [], name
        assert not DATE.search(output) and not MONEY.search(output), name
    assert local_model["requests"] == []  # The probe needs no model.


def probed_cases():
    """Generated files for the probe: the first file of each kind, of each number of receipts or invoices and of each number of pages."""
    found = {}
    for index in range(gen.CASES):
        if index in ESCALATED_RECORD:
            continue
        choices = gen.layout(index).choices
        found.setdefault(f"{choices['kind']}", index)
        found.setdefault(f"docs-{choices['invoices'] if choices['kind'] == 'invoice' else choices['receipts']}-{choices['kind'] == 'invoice'}", index)
        found.setdefault(f"pages-{choices['pages']}-{choices['kind']}", index)
    return sorted(set(found.values()))


@pytest.mark.parametrize("index", probed_cases())
def test_diagnose_generated_file_prints_no_document_text_amounts_or_dates(index, tmp_path):
    """FR-177: the probe runs on a generated PDF; its output holds no word, amount, date, code or card digit the document prints, only shapes and counts, and it reports
    an invoice file's invoices and their pages as the generator printed them and the item rows it found."""
    case = gen.layout(index)
    pdf = gen.build(tmp_path / "receipt.pdf", case)
    done, output, _ = probe(pdf, tmp_path)
    where = context(case, index)
    assert done.returncode == 0, f"{where}: {done.stderr[-300:]}"
    printed = [text for page in case.pages for _, _, text, *_ in page["items"]]
    words = {word for text in printed for word in re.findall(r"[A-Z][A-Za-z]{2,}", text)} - {"Page"}
    leaked = sorted(word for word in words if re.search(rf"(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])", output))
    assert not leaked, f"{where}: the probe printed document words {leaked}"
    assert not DATE.search(output), f"{where}: the probe printed a date"
    amounts = {money for text in printed for money in MONEY.findall(text)}
    assert not any(re.search(rf"(?<![\d.]){re.escape(amount)}(?![\d.])", output) for amount in amounts), f"{where}: the probe printed an amount"
    assert not any(code in output for doc in case.documents for code in (doc.get("number"), *(item["code"] for item in doc["items"] if item["code"]),
                                                                       *(tender["four"] for tender in doc["tenders"])) if code), f"{where}: the probe printed a code"
    assert f"=== Page {len(case.pages)} ===" in output and f"=== Page {len(case.pages) + 1} ===" not in output, where
    rows = sum(int(found) for found in re.findall(r"item tables: \d+   rows: (\d+)", output))
    assert rows == sum(1 for doc in case.documents for item in doc["items"] if item["row"]), f"{where}: {rows} rows"
    if case.choices["kind"] == "invoice":
        spans = [str(doc["first_page"] + 1) for doc in case.documents]
        assert (f"{len(spans)} invoices: pages {', '.join(spans)}" if len(spans) > 1 else "1 invoice: pages 1") in output, f"{where}: {output[-300:]}"
    else:
        assert "no invoice keys" in output, where


def test_diagnose_needs_no_model_and_a_file_that_is_no_receipt_still_gives_counts(tmp_path):
    """No model is configured for the probe (it needs none), and a file that is no receipt gives counts, not an error."""
    path = written(tmp_path, "plain.pdf", [{"items": [(40, 700, "Just a note"), (40, 40, rf.FOOTER)]}])
    done, output, _ = probe(path, tmp_path)
    assert done.returncode == 0 and "item tables: 0" in output and "Just" not in output and "note" not in output, (output[-300:], done.stderr[-300:])


# --- generator_only: the generator's own rules and its coverage ---------------------------------------------------------------------------------

def test_generator_only_twice_gives_byte_identical_pdfs(tmp_path):
    for index in range(gen.CASES):
        first, second = gen.layout(index), gen.layout(index)
        assert first == second, context(first, index)
        assert gen.build(tmp_path / "a.pdf", first).read_bytes() == gen.build(tmp_path / "b.pdf", second).read_bytes(), context(first, index)
    assert gen.layout(0, seed=gen.SEED + 1) != gen.layout(0)  # Another seed gives other receipts.


def test_generator_only_draws_at_least_a_hundred_files():
    assert gen.CASES >= 100


# Every FR-174 variation, by the tag `layouts.variations` gives a case.
REQUIRED = {
    *(f"kind:{kind}" for kind in layouts.KINDS), *(f"heading:{style}" for style in layouts.HEADINGS), *(f"columns:{style}" for style in layouts.COLUMNS),
    "code:before", "mark:apart", "mark:joined", "was", "count", "weight", "volume", "reference", "side:plain", "side:priced", *(f"off:{style}" for style in layouts.OFFS[1:]),
    *(f"tax:{style}" for style in layouts.TAXES), "tip", "gratuity", "charge", "discount", "tender:card", "tender:cash", "savings", "subtotal:printed", "subtotal:not",
    "pages:2", "receipts:1", "receipts:2", "invoices:1", "invoices:2", "invoices:3", "currency:whole", *(f"payment:{style}" for style in layouts.PAYMENTS), "worked", "rate3",
    "invoice:discount", "invoice:charge", "invoice:tax", "invoice:no_tax", "invoice:rate3",
}


def test_generator_only_every_fr174_variation_occurs():
    seen = Counter()
    for index in range(gen.CASES):
        seen.update(layouts.variations(gen.layout(index)))
    missing = sorted(tag for tag in REQUIRED if not seen[tag])
    assert not missing, f"seed {gen.SEED}: variations that no case of {gen.CASES} has: {missing}"


def test_generator_only_every_variation_is_also_read_by_a_case_that_passes_through_the_record():
    """The escalated files (strict expected failures above) never take a variation out of the Record test: each is covered by a case that is not escalated."""
    seen = Counter()
    for index in range(gen.CASES):
        if index not in ESCALATED_RECORD:
            seen.update(layouts.variations(gen.layout(index)))
    assert not sorted(tag for tag in REQUIRED if not seen[tag])


def test_generator_only_follows_its_own_rules():
    """The rules that keep each file decidable: money is integer minor units and the arithmetic holds exactly (a subtotal is the items' sum, a total is the subtotal plus
    the charge, tax, tip and gratuity less the order discount, an invoice's lines make its total and its balance is its total less its payments), a quantity times a unit
    price is the line total rounded half up, a file holds at most three invoices or two receipts, and a receipt prints a subtotal or a tax."""
    for index in range(gen.CASES):
        case = gen.layout(index)
        choices, where = case.choices, context(case, index)
        assert len(case.documents) == (choices["invoices"] if choices["kind"] == "invoice" else choices["receipts"]) <= 3, where
        assert sum(doc["pages"] for doc in case.documents) == len(case.pages), where
        for doc in case.documents:
            assert all(isinstance(item["minor"], int) for item in doc["items"]), where
            for item in doc["items"]:
                if item["quantity"] and item["unit_printed"]:
                    tenths = round(float(item["quantity"]) * 10)
                    rate = round(float(item["unit_printed"]) * 10000)
                    assert item["minor"] == (tenths * rate + 500) // 1000, f"{where}: {item}"
            if doc["kind"] == "invoice":
                assert doc["total"] == sum(item["minor"] for item in doc["items"]), where
                assert doc["balance"] == doc["total"] - doc["paid"] and doc["subtotal"] == doc["goods"], where
                continue
            assert doc["goods"] == sum(item["minor"] for item in doc["items"] if not item["charge"]), where
            assert doc["total"] == doc["goods"] + (doc["charge"] or 0) - (doc["discount"] or 0) + (doc["tax"] or 0) + (doc["tip"] or 0) + (doc["gratuity"] or 0), where
            assert doc["subtotal"] in (None, doc["goods"]) and (doc["subtotal"] is not None or doc["tax"] is not None), where
            assert (doc["tax"] == sum(minor for _, minor in doc["tax_lines"])) if doc["tax_lines"] else True, where
            assert all(tender["minor"] >= doc["total"] for tender in doc["tenders"]), where
