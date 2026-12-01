"""One text-PDF invoice read by the receipt/invoice item engine (specs/pdf-table-engine-receipts/test-contract.md), slice SL-06: SC-160 (a) - (d) and step 6, SC-155
steps 1 - 2 (INV-RATE, through the API's record) and SC-164 step 2 (3) (INV-TEXT recorded by the previous version). Slice SL-07: files of several invoices (SC-161,
SC-164 step 2 (4), SC-165 for INV-MULTI, the retry, duplicate-capture and restart variants, and the D-P9 regression).

Every file goes through the real services as tests/test_paystub_engine_record.py does: `make_pdf` into the Inbox, `capture`, `ReceiptService` (no vision call for text
pages), then `ExtractionService` with the contract's doubles (`local_model` by schema). Expected values are the contract's literals in tests/receipt_engine_fixtures.py,
never what the code produced. The model stubs classify the lines right and answer every amount wrong (STUB-INV-WRONG). The summary question's amounts are wrong but
printed: a summary amount must be printed where it is cited, or the question fails its citation check before Record sees it.
"""

from collections import Counter
import json
import re
from types import SimpleNamespace

import pytest

from conftest import assert_ledger_healthy, inbox_scan
from home_manager.core.jobs import Work
from home_manager.documents import bill_split, extraction
from home_manager.finance import receipt_tables
from home_manager.finance.ledger import Ledger
from home_manager.finance.tools import FinanceTools, PeriodInput
import receipt_engine_fixtures as rf
from test_bill_split import app  # noqa: F401  (the real app on a managed library)
from test_extraction import MISSING
from test_paystub_engine_record import Run, no_network, started  # noqa: F401  (no_network is autouse: C-net)
from test_pdf import make_pdf, pdf_store  # noqa: F401
from test_receipt_engine_record import snapshot

ENGINE = receipt_tables.read  # Kept here so a test that makes the engine fail still shapes the model double with the real one.
V58 = "typed-extraction-v58-tenders-every-receipt"
OCTOBER = PeriodInput(start="2026-10-01", end="2026-10-31")
FAILED_NOTE = "The item lines couldn't be read from the printed columns, so the reading's amounts were used; check them."
PRINTED_NO_TABLE = "Page {page}: no item table was found in the printed columns, so its amounts are the reading's; check them."


class InvoiceRun(Run):
    """One invoice fixture, read and then extracted through the real services, with the invoice doubles."""

    page = None  # A file of several invoices: the page `line` looks on, so a stub cites each invoice's own printed lines.

    def line(self, text):
        if self.page is None:
            return super().line(text)
        lines = [line for line in self.lines if bill_split.page_of(line) == self.page]
        return next((line for line in lines if line.text.startswith(text)), None) or next(line for line in lines if text in line.text)

    def runs(self, pages=None):
        """The runs of evidence lines the engine covers with item rows, and the runs it doesn't, in file order: each is one model question. pages: only the runs of
        the lines of these pages (one part of a file of several invoices; a run never crosses into another part)."""
        covered = {line_id for table in ENGINE(self.evidence).adapted for line_id in [*(row.line_id for row in table.rows), *table.spans]}
        runs = []
        for line in self.lines:
            if pages is not None and bill_split.page_of(line) not in pages:
                continue
            if not runs or (line.id in covered) != runs[-1][0]:
                runs.append([line.id in covered, []])
            runs[-1][1].append(line.id)
        return runs

    def printed(self, text, label):
        """A value citing the line starting with `label`: the text is what that line prints."""
        return {"value": text, "status": "proposed", "evidence": self.cite(label, text)}

    def amount_of(self, label):
        """The last amount the line starting with `label` prints (a rate such as `8.25%` is no amount)."""
        return re.findall(r"(?<![\d.])\d[\d,]*\.\d{2}(?![\d%.])", self.line(label).text)[-1]

    def header(self, number="INV-2041", due="2026-10-31", due_text="10/31/2026", issued="2026-10-01", issued_text="10/01/2026", **fields):
        """The summary answer: the printed keys right, the amounts `fields` (a name to a ready answer), every other field missing."""
        answer = {name: MISSING for name in extraction.HEADERS["bill"]}
        answer.update(provider=self.printed("ACME SUPPLY CO", "ACME SUPPLY CO"), invoice_number=self.printed(number, "Invoice Number"),
                      issue_date=self.printed(issued, "Invoice Date") | {"evidence": self.cite("Invoice Date", issued_text)},
                      due_date=self.printed(due, "Due Date") | {"evidence": self.cite("Due Date", due_text)}, bill_to=self.printed("Example Household", "Bill To"),
                      currency={"value": "USD", "status": "proposed", "evidence": self.cite("This invoice", "US dollars")})
        answer.update(fields)
        return answer

    def entry(self, description, label, amount, kind="other", quantity=None, unit_price=None, category="household supplies"):
        """A model line citing the printed line that starts with `label`."""
        return {"description": description, "amount": amount, "quantity": quantity, "unit_price": unit_price, "category": category, "line_holder": None,
                "line_kind": kind, "evidence": self.cite(label)}

    def stub(self, entries, wrong=True, single=False, **header):
        """The contract's `local_model` by schema: the classification of a general bill citing the issuer, one summary answer and the lines of each run (the entries
        whose first cited line is in the run; single: the whole file is one question, as an invoice read like a photographed one is). wrong: the summary's amounts are other printed amounts (STUB-INV-WRONG's spirit: nothing from the model is right)."""
        amounts = ({name: self.printed(self.amount_of(label), label) for name, label in (("invoice_total", "Subtotal"), ("invoice_subtotal", "Total"), ("invoice_tax", "Shipping"),
                                                                                        ("payments_received", "Sales Tax"), ("balance_due", "Amount Paid"))} if wrong else {})
        summary = self.header(**amounts, **header)
        runs = [[False, [line.id for line in self.lines]]] if single else self.runs()
        self.local_model["by_schema"] = {
            "Classification": [{"document_type": "bill", "evidence": self.cite("ACME SUPPLY CO"), "issuer": summary["provider"], "document_date": MISSING,
                                "bill_kind": "general", "bill_kind_evidence": []}],
            "BillSummary": [summary],
            "BillLines": [{"line_items": [entry for entry in entries if entry["evidence"][0]["line_id"] in ids]} for _, ids in runs]}
        self.questions = 2 + len(runs)
        self.before = len(self.local_model["requests"])

    def requests(self, schema):
        """This run's requests for a schema, as the model saw them: the lines and the reported tables."""
        return [json.loads(request["messages"][1]["content"]) for request in self.local_model["requests"][self.before:]
                if request["response_format"]["json_schema"]["name"] == schema]

    def extract_again(self, force=True):
        self.before = len(self.local_model["requests"])
        return self.extract(force=force)

    @property
    def record(self):
        return Ledger(self.store).record("receipt", self.run["publication"]["id"])

    @property
    def notes(self):
        """The invoice's own notes (`details_json["general"]["notes"]`), where C-note reads them."""
        return (self.record["details"] or {}).get("notes", [])

    @property
    def guesses(self):
        return (self.record["details"] or {}).get("guesses", [])


def invoice_run(pdf_store, local_model, name="INV-TEXT", pages=None):
    run = started(pdf_store, local_model, pages or rf.FIXTURES[name](), name="invoice.pdf")
    run.__class__ = InvoiceRun
    return run


# STUB-INV-WRONG: every goods amount 1.00 too high, quantities 5 and 3, unit prices 13.50 and 41.00; Shipping and Sales Tax listed as lines.
def wrong_lines(run, shipping="Shipping", tax="Sales Tax", listed=True):
    entries = [run.entry("Widget A", "Widget A", "51.00", quantity="5", unit_price="13.50"),
               run.entry("Install labor", "Install labor", "101.00", quantity="3", unit_price="41.00")]
    if listed:
        entries += [run.entry("Shipping", shipping, "11.00"), run.entry("Sales Tax", tax, "13.38", "tax_fee")]
    return entries


def invoice(pdf_store, local_model, name="INV-TEXT", listed=True, extract=True, **header):
    run = invoice_run(pdf_store, local_model, name)
    run.stub(wrong_lines(run, listed=listed), **header)
    if extract:
        run.extract()
    return run


# --- Shared checks (the contract's "Shared checks") --------------------------------------------------------------------------------

def items_of(record, *more):
    """C-items: (description, line_total_minor, line_kind) by position, then the more fields named."""
    return [(item["description"], item["line_total_minor"], item["line_kind"], *[item[name] for name in more]) for item in record["items"]]


def auto(record):
    """C-auto."""
    assert record["review_status"] == "verified" and record["issues"] == [], record["issues"]


def reasons(record, *facts):
    """C-reason: exactly one issue holds every fact, and the invoice waits in To check."""
    assert len([issue for issue in record["issues"] if all(fact in issue for fact in facts)]) == 1, (facts, record["issues"])
    assert record["review_status"] == "needs_review"


def no_grid(run):
    """C-no-grid: every table a request after the classification carried is the item engine's, never the reader's printed grid."""
    for request in [*run.requests("BillSummary"), *run.requests("BillLines")]:
        assert all("-layout-table-" not in table["table_id"] for table in request.get("reported_tables", [])), request["reported_tables"]


def planned_questions(run):
    """C-model-calls: the classification once, the summary once (no `InvoiceBill` re-read) and one lines question per run of lines, nothing more."""
    asked = run.asked()
    assert asked.count("Classification") == 1 and asked.count("BillSummary") == 1
    assert asked.count("BillLines") == run.questions - 2
    assert len(asked) == run.questions


def finished(run):
    """What every record test ends with: C-money and C-ledger."""
    receipt_id = run.run["publication"]["id"]
    with run.store.connection() as db:
        row = db.execute("SELECT typeof(total_minor),currency,document_kind FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        assert tuple(row) == ("integer", "USD", "bill")
        assert {kind for (kind,) in db.execute("SELECT typeof(line_total_minor) FROM receipt_items WHERE receipt_id=?", (receipt_id,))} == {"integer"}
    assert_ledger_healthy(run.store)


def expect_inv_text(run, total=True):
    """EXP-INV-TEXT: a general bill with `invoice` set, its four lines, the invoice amounts, the checks that hold and C-auto."""
    record, exp = run.record, rf.EXP_INV_TEXT
    assert record["bill_kind"] == "general" and record["invoice"] is not None
    assert items_of(record, "quantity", "unit_price_minor") == [("Widget A", 5000, "other", "4", 1250), ("Install labor", 10000, "other", "2.5", 4000),
                                                                ("Shipping", 1000, "other", None, None), ("Sales Tax", 1238, "tax_fee", None, None)]
    assert [item["description"] for item in record["items"]] == [name for name, _ in exp["items"]]
    assert all("unit_price" not in (item["details"] or {}) for item in record["items"])  # Whole-cent unit prices keep no printed text.
    invoice_ = record["invoice"]
    assert (invoice_["total_minor"], invoice_["subtotal_minor"], invoice_["tax_minor"], invoice_["payments_received_minor"], invoice_["balance_due_minor"]) == (
        exp["total"], exp["subtotal"], exp["tax"], exp["paid"], exp["balance"])
    assert (record["total_minor"], record["amount_due_minor"]) == (exp["total"], exp["balance"])
    assert sum(item["line_total_minor"] for item in record["items"]) == exp["total"]  # Lines = invoice total.
    assert 5000 + 10000 == exp["subtotal"]  # Goods lines = subtotal.
    if total:
        auto(record)


def amounts_nowhere(run, text):
    """The printed `8.25%` is no amount anywhere: not a line, a quantity, a unit price, nor a summary value."""
    record = run.record
    for item in record["items"]:
        assert text not in json.dumps([item["quantity"], item["unit_price_minor"], item["line_total_minor"]])
    assert 825 not in [item["line_total_minor"] for item in record["items"]] and 825 not in [item["unit_price_minor"] for item in record["items"]]
    assert 825 not in (record["invoice"]["subtotal_minor"], record["invoice"]["tax_minor"], record["invoice"]["total_minor"])
    assert all(item["quantity"] != "8.25" for item in record["items"])


# === SC-160 step 1 and 2: invoices on the engine (INV-TEXT) ============================================================================

def test_sc160_step1_an_invoice_is_read_from_its_printed_cells_although_every_stub_amount_is_wrong(pdf_store, local_model):
    run = invoice(pdf_store, local_model)
    expect_inv_text(run)
    planned_questions(run)  # One BillSummary, no InvoiceBill re-read.
    no_grid(run)
    amounts_nowhere(run, "8.25")
    assert [request for request in run.requests("BillLines") if any(table["table_id"].startswith("page-1-items-") for table in request.get("reported_tables", []))]
    assert not [note for note in (*run.notes, *run.record["issues"]) if "charge lines couldn't be read" in note or "no charge table" in note]
    assert run.guesses == []
    finished(run)


def test_sc160_step1_the_engines_cells_cite_the_printed_words_and_the_lines_of_each_row(pdf_store, local_model):
    run = invoice(pdf_store, local_model)
    records = run.run["result"]["rows"]
    assert [row["cell_evidence"]["amount"]["quote"] for row in records[:2]] == ["50.00", "100.00"]  # An engine cell, never a reader's printed grid.
    assert [row["cell_evidence"]["quantity"]["quote"] for row in records[:2]] == ["4", "2.5"]
    assert [row["cell_evidence"]["unit_price"]["quote"] for row in records[:2]] == ["12.50", "40.00"]
    assert [row["amount"] for row in records] == ["50.00", "100.00", "10.00", "12.38"]


def test_sc160_step2_the_invoice_counts_its_total_on_its_date_as_todays_invoices_do(pdf_store, local_model):
    run = invoice(pdf_store, local_model)
    rows = FinanceTools(run.store).get_spending(OCTOBER)["by_currency"]
    assert rows[0]["spending"]["minor"] == rf.EXP_INV_TEXT["total"]
    assert run.record["due_date"] == "2026-10-31"
    finished(run)


# === SC-160 (b): a stub that omits Shipping and Sales Tax ==================================================================================

def test_sc160_b_shipping_and_sales_tax_come_from_their_anchors_when_the_model_omits_them(pdf_store, local_model):
    run = invoice(pdf_store, local_model, listed=False)
    expect_inv_text(run)
    planned_questions(run)
    assert [item["category"] for item in run.record["items"][:2]] == ["household supplies"] * 2  # The model's categories of the goods lines stay; the anchors' lines have none to keep.
    finished(run)


# === SC-160 (c): a discount between the subtotal and the shipping (INV-DISC) ========================================================

def test_sc160_c_an_invoice_discount_is_a_credit_line_and_the_checks_hold(pdf_store, local_model):
    run = invoice_run(pdf_store, local_model, "INV-DISC")
    run.stub(wrong_lines(run))
    run.extract()
    record = run.record
    assert items_of(record) == [("Widget A", 5000, "other"), ("Install labor", 10000, "other"), ("Discount", -1500, "credit"), ("Shipping", 1000, "other"),
                                ("Sales Tax", 1238, "tax_fee")]
    assert record["invoice"]["total_minor"] == 15738 == sum(item["line_total_minor"] for item in record["items"])  # Lines = total.
    assert 5000 + 10000 == record["invoice"]["subtotal_minor"] == 15000  # Goods = subtotal.
    assert 15000 - 1500 + 1000 + 1238 == 15738
    assert (record["total_minor"], record["amount_due_minor"]) == (15738, 0)
    auto(record)
    finished(run)


# === SC-160 (d): a subtotal the goods don't make (INV-SUBBAD) ====================================================================

def test_sc160_d_goods_that_miss_the_printed_subtotal_send_the_invoice_to_review_naming_both_amounts(pdf_store, local_model):
    run = invoice_run(pdf_store, local_model, "INV-SUBBAD")
    run.stub(wrong_lines(run))
    run.extract()
    record = run.record
    assert items_of(record) == [("Widget A", 5000, "other"), ("Install labor", 10000, "other"), ("Shipping", 1000, "other"), ("Sales Tax", 1238, "tax_fee")]
    reasons(record, "150.00", "160.00", "goods")  # The goods lines and the subtotal.
    reasons(record, "182.38", "172.38")  # The total check: 160.00 + 10.00 + 12.38.
    assert len(record["issues"]) == 2 and not [issue for issue in record["issues"] if "column" in issue.lower()]
    finished(run)


# === SC-155 steps 1 and 2: a unit price with more decimals than the currency (INV-RATE) ===============================================

def test_sc155_step1_a_unit_price_with_three_decimals_keeps_its_printed_text_and_the_product_checks_on_it(pdf_store, local_model):
    run = invoice_run(pdf_store, local_model, "INV-RATE")
    run.stub([*wrong_lines(run), run.entry("Printing", "Printing", "11.20", quantity="100", unit_price="0.10")])
    run.extract()
    record = run.record
    printing = next(item for item in record["items"] if item["description"] == "Printing")
    assert (printing["quantity"], printing["unit_price_minor"], printing["line_total_minor"]) == ("120", 9, 1020)  # 0.085 is 8.5 cents: half up is 9.
    assert printing["details"]["unit_price"]["text"] == "0.085" and printing["details"]["unit_price"]["locator"]["quotes"] == ["0.085"] or "0.085" in json.dumps(
        printing["details"]["unit_price"]["locator"])
    assert [issue for issue in record["issues"] if "Amount has more precision than USD allows" in issue] == []
    # 120 x 0.085 = 10.20 on the printed price holds (120 x 0.09 = 10.80 would fail it): no "quantity times unit price" issue, and C-auto below.
    assert [issue for issue in record["issues"] if "quantity times unit price" in issue] == []
    assert [(item["description"], item["line_total_minor"]) for item in record["items"] if item["description"] in ("Widget A", "Install labor")] == [("Widget A", 5000),
                                                                                                                                          ("Install labor", 10000)]
    assert all("unit_price" not in (item["details"] or {}) for item in record["items"] if item["description"] != "Printing")
    invoice_ = record["invoice"]
    assert (invoice_["total_minor"], invoice_["subtotal_minor"], invoice_["tax_minor"]) == (18342, 16020, 1322)
    assert 5000 + 10000 + 1020 == 16020 and sum(item["line_total_minor"] for item in record["items"]) == 18342
    auto(record)
    finished(run)


def qty_invoice_pages():
    """INV-TEXT's page with no Amount column (CR1-6): `Qty` and `Unit Price` only, so each line total is worked out as quantity x unit price (4 x 12.50, 2.5 x 40.00)."""
    found = rf.left(780, "ACME SUPPLY CO") + rf.left(768, "Invoice Number INV-2041") + rf.left(756, "Invoice Date 10/01/2026") + rf.left(744, "Due Date 10/31/2026")
    found += rf.left(732, "Bill To: Example Household") + rf.row_items(708, [(40, "Description"), (rf.QTY, "Qty", True), (rf.R, "Unit Price", True)])
    for index, (label, qty, price, _) in enumerate(rf.INV_TEXT_ROWS):
        found += rf.row_items(692 - 16 * index, [(40, label), (rf.QTY, qty, True), (rf.R, price, True)])
    for number, (label, amount) in enumerate((("Subtotal", "150.00"), ("Shipping", "10.00"), ("Sales Tax 8.25%", "12.38"), ("Total", "172.38"), ("Amount Paid", "172.38"),
                                              ("Balance Due", "0.00"))):
        found += rf.amounts_at(652 - 16 * number, label, (rf.R, amount))
    return [rf.page_of(found, rf.INVOICE_FOOTER)]


def test_cr1_6_an_invoice_line_total_worked_out_from_its_quantity_and_unit_price_keeps_the_formula_and_where_it_is_printed(pdf_store, local_model):
    run = invoice_run(pdf_store, local_model, pages=qty_invoice_pages())
    run.stub(wrong_lines(run))
    run.extract()
    record = run.record
    assert items_of(record, "quantity", "unit_price_minor") == [("Widget A", 5000, "other", "4", 1250), ("Install labor", 10000, "other", "2.5", 4000),
                                                                 ("Shipping", 1000, "other", None, None), ("Sales Tax", 1238, "tax_fee", None, None)]
    worked = [(item["details"] or {}).get("line_total_worked_out") for item in record["items"]]
    assert [(entry["quantity"], entry["unit_price"]) for entry in worked[:2]] == [("4", "12.50"), ("2.5", "40.00")]
    assert [entry["locator"]["quotes"] for entry in worked[:2]] == [["Widget A | 4 | 12.50"], ["Install labor | 2.5 | 40.00"]]
    assert [entry["locator"]["line_ids"] for entry in worked[:2]] == [["page-1-layout-table-1-row-1"], ["page-1-layout-table-1-row-2"]]
    assert worked[2:] == [None, None]  # Shipping and tax come from their anchors, not from a quantity and a price.
    assert [note for note in run.notes if "worked out as 4 \u00d7 12.50 = 50.00" in note and "makes the subtotal 150.00" in note]
    with run.store.connection() as db:  # The persisted rows carry it too.
        stored = [json.loads(found[0] or "null") for found in db.execute("SELECT details_json FROM receipt_items WHERE receipt_id=? ORDER BY position", (run.run["publication"]["id"],))]
    assert [bool((details or {}).get("line_total_worked_out")) for details in stored] == [True, True, False, False]
    assert (record["invoice"]["total_minor"], record["invoice"]["subtotal_minor"]) == (17238, 15000)
    finished(run)


def test_sc155_step2_the_record_the_page_reads_sends_the_printed_text_of_the_unit_price(pdf_store, local_model):
    run = invoice_run(pdf_store, local_model, "INV-RATE")
    run.stub([*wrong_lines(run), run.entry("Printing", "Printing", "11.20", quantity="100", unit_price="0.10")])
    run.extract()
    printing = next(item for item in run.record["items"] if item["description"] == "Printing")
    assert printing["display"]["unit_price_minor"] == "0.085"  # The text the page shows, built from the server's value; the page does no money work.
    assert next(item for item in run.record["items"] if item["description"] == "Widget A")["display"]["unit_price_minor"] == "12.50 USD"


# === SC-160 step 6: held corrections keep guarding an invoice's lines ===================================================================

MEMBERS = ["alex", "blair"]


def test_sc160_step6_a_held_correction_still_guards_the_lines_of_an_invoice_read_again_by_the_engine(pdf_store, local_model, monkeypatch):
    run = invoice_run(pdf_store, local_model)
    seed = [run.entry("Install labor", "Install labor", "100.00"), run.entry("Shipping", "Shipping", "10.00"), run.entry("Sales Tax", "Sales Tax", "12.38", "tax_fee")]
    run.stub(seed, wrong=False, single=True)
    with monkeypatch.context() as patch:
        patch.setattr(extraction, "EXTRACTION_VERSION", V58)
        patch.setattr(extraction.receipt_tables, "read", lambda evidence, currency=None: (_ for _ in ()).throw(RuntimeError("injected engine fault")))
        run.extract()
    receipt_id = run.run["publication"]["id"]
    assert run.run["prompt_version"] == V58
    assert [(item["description"], item["line_total_minor"]) for item in run.record["items"]][0] == ("Install labor", 10000)
    assert FAILED_NOTE in run.notes
    labor_id = run.record["items"][0]["id"]
    Ledger(run.store).correct_line(receipt_id, 1, "member", "alex", members=MEMBERS)
    run.stub(wrong_lines(run))  # The same file read again under the new version: the engine's line 1 is Widget A 50.00.
    run.extract_again()
    record = run.record
    assert run.run["prompt_version"] == extraction.EXTRACTION_VERSION and run.run["publication"]["id"] == receipt_id
    assert [(item["description"], item["line_total_minor"]) for item in record["items"]][:2] == [("Widget A", 5000), ("Install labor", 10000)]
    reasons(record, "line 1", "wasn't applied", "50.00", "100.00")
    assert record["items"][0]["member_id"] is None  # Line 1 (Widget A) got no member: the correction was held, not applied to it.
    assert record["items"][1]["id"] == labor_id  # Install labor is the item you worked on, found again by its name and amount (today's identity rule, as SC-119's Basic Plan).
    finished(run)


# === SC-164 step 2 (3): INV-TEXT recorded by the previous version ===============================================================================

def test_sc164_3_an_invoice_recorded_by_the_previous_version_is_read_again_by_the_engine(pdf_store, local_model, monkeypatch):
    run = invoice_run(pdf_store, local_model)
    seed = [run.entry("Widget A", "Widget A", "50.00", quantity="4", unit_price="12.50"), run.entry("Install labor", "Install labor", "100.00", quantity="2.5", unit_price="40.00"),
            run.entry("Shipping", "Shipping", "10.00"), run.entry("Sales Tax", "Sales Tax", "12.38", "tax_fee")]
    run.stub(seed, wrong=False, single=True)
    with monkeypatch.context() as patch:
        patch.setattr(extraction, "EXTRACTION_VERSION", V58)
        patch.setattr(extraction.receipt_tables, "read", lambda evidence, currency=None: (_ for _ in ()).throw(RuntimeError("injected engine fault")))
        run.extract()
    seeded, receipt_id = run.run["id"], run.run["publication"]["id"]
    assert run.run["prompt_version"] == V58 and extraction.EXTRACTION_VERSION != V58
    assert FAILED_NOTE in run.notes
    run.stub(wrong_lines(run))
    run.extract_again(force=False)
    assert run.run["id"] != seeded and run.run["prompt_version"] == extraction.EXTRACTION_VERSION and run.run["publication"]["id"] == receipt_id
    expect_inv_text(run)
    assert FAILED_NOTE not in run.notes
    finished(run)


# === SC-165-style and FR-165 / FR-164 for an invoice ===================================================================================

def test_fr165_an_invoice_whose_engine_failed_is_read_like_a_photographed_one_with_the_failure_note(pdf_store, local_model, monkeypatch):
    run = invoice_run(pdf_store, local_model)
    exact = [run.entry("Widget A", "Widget A", "50.00", quantity="4", unit_price="12.50"), run.entry("Install labor", "Install labor", "100.00", quantity="2.5", unit_price="40.00"),
             run.entry("Shipping", "Shipping", "10.00"), run.entry("Sales Tax", "Sales Tax", "12.38", "tax_fee")]
    run.stub(exact, wrong=False, single=True)
    monkeypatch.setattr(extraction.receipt_tables, "read", lambda evidence, currency=None: (_ for _ in ()).throw(RuntimeError("injected engine fault")))
    run.extract()
    record = run.record
    assert FAILED_NOTE in run.notes
    assert [(item["description"], item["line_total_minor"]) for item in record["items"]] == [(name, minor) for name, minor in rf.EXP_INV_TEXT["items"]]
    assert run.asked().count("BillSummary") == 1  # The failure is silent to the summary: it is asked once.
    for request in run.requests("BillLines"):
        assert all("-layout-table-" not in table["table_id"] for table in request.get("reported_tables", []))


def test_fr164_a_text_page_with_no_item_table_adds_the_note_to_an_invoice_read_as_a_photographed_one(pdf_store, local_model):
    flat = [{"items": [(40, 780, "ACME SUPPLY CO"), (40, 768, "Invoice Number INV-3001"), (40, 756, "Invoice Date 10/01/2026"), (40, 744, "Due Date 10/31/2026"),
                       (40, 732, "Bill To: Example Household"), (40, 720, "Total due 45.00 for services"),
                       (40, 40, rf.INVOICE_FOOTER)]}]
    run = invoice_run(pdf_store, local_model, pages=flat)
    line = run.line("Total due")
    run.local_model["by_schema"] = {
        "Classification": [{"document_type": "bill", "evidence": run.cite("ACME SUPPLY CO"), "issuer": run.printed("ACME SUPPLY CO", "ACME SUPPLY CO"), "document_date": MISSING,
                            "bill_kind": "general", "bill_kind_evidence": []}],
        "BillSummary": [run.header(number="INV-3001", due_text="10/31/2026", invoice_total={"value": "45.00", "status": "proposed", "evidence": run.cite("Total due", "45.00")})],
        "BillLines": [{"line_items": [{"description": "Services", "amount": "45.00", "quantity": None, "unit_price": None, "category": "household supplies", "line_holder": None,
                                       "line_kind": "other", "evidence": [{"line_id": line.id, "quote": line.text}]}]}]}
    run.before = len(run.local_model["requests"])
    run.extract()
    record = run.record
    assert record["invoice"] is not None and [(item["description"], item["line_total_minor"]) for item in record["items"]] == [("Services", 4500)]
    assert PRINTED_NO_TABLE.format(page=1) in run.notes
    assert run.asked().count("BillSummary") == 1
    assert_ledger_healthy(run.store)


def test_fr171_a_bill_that_is_not_an_invoice_never_sees_the_item_engine_even_when_it_fails(pdf_store, local_model, monkeypatch):
    import test_bill_engine_record as record_tests
    asked = []

    def fails(evidence, currency=None):
        asked.append(1)
        raise RuntimeError("injected engine fault")
    monkeypatch.setattr(extraction.receipt_tables, "read", fails)
    run = record_tests.util(pdf_store, local_model)
    assert asked == [1]  # The engine reads every text bill once; only an invoice uses what it read.
    assert run.record["invoice"] is None
    assert FAILED_NOTE not in run.notes and not [note for note in (*run.notes, *run.record["issues"]) if "item table" in note or "item lines" in note]
    assert_ledger_healthy(run.store)


# === SL-07: files of several invoices (INV-MULTI, INV-MIXED, INV-JOIN) ==================================================================

# Each page's keys as the model reads them (number, issue date as printed and as read, due date as printed and as read).
KEYS = {1: ("INV-2041", "10/01/2026", "2026-10-01", "10/31/2026", "2026-10-31"), 2: ("INV-2042", "10/08/2026", "2026-10-08", "11/07/2026", "2026-11-07"),
        3: ("INV-2043", "10/15/2026", "2026-10-15", "11/14/2026", "2026-11-14")}
# EXP-INV(2) and EXP-INV(3): (description, line total, line_kind, quantity, unit price) per line, then total, subtotal, tax, paid, balance.
EXP_INV = {2: {"items": [("Widget A", 2500, "other", "2", 1250), ("Shipping", 500, "other", None, None), ("Sales Tax", 206, "tax_fee", None, None)],
               "total": 3206, "subtotal": 2500, "tax": 206, "paid": 0, "balance": 3206},
           3: {"items": [("Install labor", 4000, "other", "1", 4000), ("Sales Tax", 330, "tax_fee", None, None)],
               "total": 4330, "subtotal": 4000, "tax": 330, "paid": 4330, "balance": 0}}
SPLIT_NOTE = "Split from a file holding several bills"
MERGED_NOTE = "A part of this file is an invoice, so the file was read as one document."


def page_entries(run, page):
    """One invoice page's model lines, every goods amount 1.00 too high (STUB-INV-WRONG's spirit): the lines of the page, in printed order."""
    run.page = page
    goods = {1: [("Widget A", "51.00", "5", "13.50"), ("Install labor", "101.00", "3", "41.00")], 2: [("Widget A", "26.00", "3", "13.50")],
             3: [("Install labor", "41.00", "2", "41.00")]}[page]
    charges = {1: [("Shipping", "11.00", "other"), ("Sales Tax", "13.38", "tax_fee")], 2: [("Shipping", "6.00", "other"), ("Sales Tax", "3.06", "tax_fee")],
               3: [("Sales Tax", "4.30", "tax_fee")]}[page]
    return [run.entry(name, name, amount, quantity=quantity, unit_price=unit) for name, amount, quantity, unit in goods] + [run.entry(name, name, amount, kind)
                                                                                                                                for name, amount, kind in charges]


def page_summary(run, page):
    """One invoice page's summary answer: its own keys printed right, the amounts other printed amounts."""
    run.page = page
    number, issued_text, issued, due_text, due = KEYS[page]
    amounts = {name: run.printed(run.amount_of(label), label) for name, label in (("invoice_total", "Subtotal"), ("invoice_subtotal", "Total"), ("invoice_tax", "Subtotal"),
                                                                                ("payments_received", "Sales Tax"), ("balance_due", "Amount Paid"))}
    return run.header(number=number, due=due, due_text=due_text, issued=issued, issued_text=issued_text, **amounts)


def multi_stub(run, groups=((1,), (2,), (3,)), bills=(), whole=False, failing=None):
    """The contract's `local_model` by schema for a file of several invoices, one answer per part in file order: the file's classification, then each part's, each
    part's summary, then the lines of each run of the part. groups: the pages of each part; bills: the pages that are plain bills (INV-MIXED's page 3), whose summary
    names only the provider and whose lines are none; whole: the file is then read again as one document, so the first part's summary is asked once more and every
    run of the whole file has an (empty) lines answer; failing: the part whose summary is a model error."""
    classes, summaries, lines = [], [], []
    for pages in groups:
        run.page = pages[0]
        if pages[0] in bills:
            provider = {"value": "CITY POWER & WATER", "status": "proposed", "evidence": run.cite("CITY POWER & WATER")}
            summaries.append({**{name: MISSING for name in extraction.HEADERS["bill"]}, "provider": provider})
            classes.append({"document_type": "bill", "evidence": run.cite("CITY POWER & WATER"), "issuer": provider, "document_date": MISSING, "bill_kind": "general",
                            "bill_kind_evidence": []})
            lines += [{"line_items": []} for _ in run.runs(pages)]
            continue
        summary = page_summary(run, pages[0])
        summaries.append(summary)
        classes.append({"document_type": "bill", "evidence": run.cite("ACME SUPPLY CO"), "issuer": summary["provider"], "document_date": MISSING, "bill_kind": "general",
                        "bill_kind_evidence": []})
        entries = [entry for page in pages for entry in page_entries(run, page)]
        lines += [{"line_items": [entry for entry in entries if entry["evidence"][0]["line_id"] in ids]} for _, ids in run.runs(pages)]
    if failing is not None:
        summaries[failing] = {"unexpected": "not a summary"}
    run.page = None
    if whole:
        summaries.append(summaries[0])
        lines += [{"line_items": []} for _ in run.runs()]
    run.local_model["by_schema"] = {"Classification": [classes[0], *classes] if len(classes) > 1 else classes, "BillSummary": summaries, "BillLines": lines}
    run.questions = sum(len(replied) for replied in run.local_model["by_schema"].values())
    run.before = len(run.local_model["requests"])


def records_of(run):
    """The file's bills by segment: [(segment, id, Ledger record)]."""
    blob = run.service.get(run.parse_id)["blob_hash"]
    with run.store.connection() as db:
        found = [(row["segment"], row["id"]) for row in db.execute("SELECT segment,id FROM receipts WHERE blob_hash=? ORDER BY segment", (blob,))]
    return [(segment, receipt_id, Ledger(run.store).record("receipt", receipt_id)) for segment, receipt_id in found]


def segments_of(run):
    with run.store.connection() as db:
        return [tuple(row) for row in db.execute("SELECT ordinal,first_line_id,last_line_id,status,source FROM document_segments WHERE document_id=? ORDER BY ordinal",
                                                 (run.doc["id"],))]


def expect_page(record, page):
    """EXP-INV-TEXT (page 1) or EXP-INV(2) / EXP-INV(3): the lines, the invoice amounts, the checks that hold and C-auto."""
    exp = rf.EXP_INV_TEXT if page == 1 else EXP_INV[page]
    assert record["invoice"] is not None and record["invoice"]["number"] == KEYS[page][0]
    assert [(item["description"], item["line_total_minor"]) for item in record["items"]] == [(name, minor) for name, minor, *_ in exp["items"]]
    if page != 1:
        assert items_of(record, "quantity", "unit_price_minor") == [(name, minor, kind, quantity, unit) for name, minor, kind, quantity, unit in exp["items"]]
    invoice_ = record["invoice"]
    assert (invoice_["total_minor"], invoice_["subtotal_minor"], invoice_["tax_minor"], invoice_["payments_received_minor"], invoice_["balance_due_minor"]) == (
        exp["total"], exp["subtotal"], exp["tax"], exp["paid"], exp["balance"])
    assert sum(item["line_total_minor"] for item in record["items"]) == exp["total"]
    auto(record)


def expect_multi(run):
    """SC-161 step 1's end state: three segments, the three invoices with their notes and totals, none confirmed, spending 247.74."""
    found = records_of(run)
    assert [segment for segment, _, _ in found] == [0, 1, 2]
    for (_, _, record), page in zip(found, (1, 2, 3)):
        expect_page(record, page)
        assert SPLIT_NOTE in ((record["details"] or {}).get("notes", [])) and record["bill_kind"] == "general"
    rows = segments_of(run)
    assert [row[0] for row in rows] == [0, 1, 2] and all(row[3] != "confirmed" for row in rows)
    ids = [line.id for line in run.lines if line.text.strip()]
    spans = [(ids.index(first), ids.index(last)) for _, first, last, _, _ in rows]
    assert spans[0][0] == 0 and spans[-1][1] == len(ids) - 1 and all(spans[i][1] + 1 == spans[i + 1][0] for i in range(2))
    assert [(page_of_line(run, first), page_of_line(run, last)) for _, first, last, _, _ in rows] == [(1, 1), (2, 2), (3, 3)]
    for day, minor in (("2026-10-31", 17238), ("2026-11-07", 3206), ("2026-11-14", 4330)):  # An invoice counts on its due date, as INV-TEXT's does.
        assert spending(run.store, day, day) == minor
    assert spending(run.store, "2026-10-01", "2026-11-30") == 24774


def spending(store, start, end):
    rows = FinanceTools(store).get_spending(PeriodInput(start=start, end=end))["by_currency"]
    return rows[0]["spending"]["minor"] if rows else 0


def page_of_line(run, line_id):
    return bill_split.page_of(next(line for line in run.lines if line.id == line_id))


def multi_run(pdf_store, local_model, name="INV-MULTI", groups=((1,), (2,), (3,)), file="invoices.pdf", pages=None, **options):
    """A file of several invoices captured and read, its stubs set (one answer per part)."""
    run = invoice_run(pdf_store, local_model, name, pages=pages or rf.FIXTURES[name]()) if file is None else started(pdf_store, local_model, pages or rf.FIXTURES[name](),
                                                                                                                    name=file)
    run.__class__ = InvoiceRun
    multi_stub(run, groups, **options)
    return run


def extract_expecting(run, status):
    """Extract once without the helper's success assertion: the run's final row."""
    config = extraction.ReasoningConfig(base_url=run.local_model["config"].base_url, model="synthetic-reasoning")
    run_id, _ = run.extraction.enqueue(run.doc["id"], run.parse_id, config, force=True)
    run.extraction.run(run_id, Work.detached())
    run.run = run.extraction.get(run_id)
    assert run.run["status"] == status, run.run["error"]
    return run.run


def seed_one_document(run, patch):
    """INV-MULTI recorded the way START_HEAD's version records it: one undecided invoice (segment 0). The previous version, the engine fault double and a split rule that
    finds one part give the reading the new code can't reproduce; the stubs are right (the first page's invoice, its lines exact)."""
    exact = [run.entry("Widget A", "Widget A", "50.00", quantity="4", unit_price="12.50"), run.entry("Install labor", "Install labor", "100.00", quantity="2.5", unit_price="40.00"),
             run.entry("Shipping", "Shipping", "10.00"), run.entry("Sales Tax", "Sales Tax", "12.38", "tax_fee")]
    run.stub(exact, wrong=False, single=True)
    patch.setattr(extraction, "EXTRACTION_VERSION", V58)
    patch.setattr(extraction.receipt_tables, "read", lambda evidence, currency=None: (_ for _ in ()).throw(RuntimeError("injected engine fault")))
    patch.setattr(bill_split, "bill_parts", lambda lines, anchors=None, invoice=False: bill_split.BillSplit([(0, len(lines))]))
    run.extract()


# --- SC-161 ------------------------------------------------------------------------------------------------------------------------------

def test_sc161_step1_a_file_of_three_invoices_is_split_into_three_each_read_by_the_engine(pdf_store, local_model):
    run = multi_run(pdf_store, local_model)
    run.extract()
    expect_multi(run)
    asked = run.asked()
    assert asked.count("Classification") == 4 and asked.count("BillSummary") == 3  # The file's, then each part's; each part's summary once, no re-read.
    assert run.run["result"]["split_notes"] == [] and run.run["publication"]["split_confirmed"] is False
    assert [segment["ordinal"] for segment in run.run["publication"]["segments"]] == [0, 1, 2]
    assert len(asked) == run.questions
    for request in run.requests("BillLines"):
        assert all("-layout-table-" not in table["table_id"] for table in request.get("reported_tables", []))
    finished_multi(run)


def finished_multi(run):
    with run.store.connection() as db:
        assert {tuple(row) for row in db.execute("SELECT typeof(total_minor),currency,document_kind FROM receipts WHERE blob_hash=?",
                                                 (run.service.get(run.parse_id)["blob_hash"],))} == {("integer", "USD", "bill")}
    assert_ledger_healthy(run.store)


def test_sc161_step1_the_segments_api_lists_the_three_invoices_not_confirmed(app, local_model):
    from test_bill_split import extract_through_app, started_in
    client, manager = app
    run = started_in(manager, local_model, rf.FIXTURES["INV-MULTI"]())
    run.__class__ = InvoiceRun
    multi_stub(run)
    extract_through_app(manager, run)
    shown = client.get(f"/api/documents/{run.doc['id']}/segments").json()
    assert shown["confirmed"] is False and len(shown["segments"]) == 3
    assert [row["kind"] for row in shown["segments"]] == ["bill"] * 3 and [row["status"] for row in shown["segments"]] == ["proposed"] * 3


def test_sc161_step2_a_file_mixing_invoices_with_a_bill_is_one_document_with_todays_note(pdf_store, local_model):
    run = started(pdf_store, local_model, rf.FIXTURES["INV-MIXED"](), name="mixed.pdf")
    run.__class__ = InvoiceRun
    multi_stub(run, bills=(3,), whole=True)
    run.extract()
    [(segment, _, record)] = records_of(run)
    assert segment == 0 and segments_of(run) == []
    assert run.run["result"]["split_notes"] == [MERGED_NOTE] and "segments" not in run.run["publication"]
    assert SPLIT_NOTE not in ((record["details"] or {}).get("notes", []))  # The value of the merged document is not asserted (G8).
    assert_ledger_healthy(run.store)


def test_sc161_c_an_invoice_page_with_no_amount_due_joins_the_page_before_with_the_reason_naming_it(pdf_store, local_model):
    run = started(pdf_store, local_model, rf.FIXTURES["INV-JOIN"](), name="join.pdf")
    run.__class__ = InvoiceRun
    multi_stub(run, ((1, 2), (3,)))
    run.extract()
    found = records_of(run)
    assert [segment for segment, _, _ in found] == [0, 1]
    reasons(found[0][2], "Page 2", "no amount due", "before it")
    expect_page(found[1][2], 3)
    assert [(page_of_line(run, first), page_of_line(run, last)) for _, first, last, _, _ in segments_of(run)] == [(1, 2), (3, 3)]
    assert_ledger_healthy(run.store)


def test_sc161_d_a_split_rule_fault_reads_the_invoice_file_as_one_document_with_reason_d(pdf_store, local_model, monkeypatch, caplog):
    run = started(pdf_store, local_model, rf.FIXTURES["INV-MULTI"](), name="fault.pdf")
    run.__class__ = InvoiceRun
    exact = [run.entry("Widget A", "Widget A", "50.00", quantity="4", unit_price="12.50"), run.entry("Install labor", "Install labor", "100.00", quantity="2.5", unit_price="40.00"),
             run.entry("Shipping", "Shipping", "10.00"), run.entry("Sales Tax", "Sales Tax", "12.38", "tax_fee")]
    run.stub(exact, wrong=False)

    def broken(*args, **kwargs):
        raise RuntimeError("injected split fault")

    monkeypatch.setattr(bill_split, "bill_parts", broken)
    run.extract()
    [(segment, _, record)] = records_of(run)
    assert segment == 0 and segments_of(run) == []
    assert any(issue == extraction.BILL_SPLIT_FAILED for issue in record["issues"]) and record["review_status"] == "needs_review"
    assert extraction.BILL_SPLIT_FAILED == "Where each bill starts couldn't be read, so the file was read as one; check whether it holds more than one bill."
    failures = [entry for entry in caplog.records if "bill split" in entry.getMessage()]
    assert len(failures) == 1 and "RuntimeError" in failures[0].getMessage()
    assert not [entry for entry in caplog.records if "ACME" in entry.getMessage() or "172.38" in entry.getMessage()]
    assert_ledger_healthy(run.store)


def key_of(text, invoice=True):
    key = bill_split.key_of(SimpleNamespace(id="page-1-layout-line-1", text=text), invoice)
    return None if key is None else (key.kind, key.value)


def test_sc161_step5_the_three_invoice_number_labels_are_one_key_and_the_invoice_date_reads_like_a_statement_date():
    assert key_of("Invoice Number INV-2041") == key_of("Invoice No. INV-2041") == key_of("Invoice # INV-2041") == key_of("invoice no: inv-2041") == ("invoice_number", "inv-2041")
    assert key_of("Invoice Date 10/01/2026") == ("invoice_date", (10, 1, 2026)) and key_of("Invoice Date 10/01/2026")[1] == key_of("Statement Date 10/01/2026")[1]
    assert key_of("Invoice Notes see below") is None and key_of("Invoice Number") is None
    for text in ("Invoice Number INV-2041", "Invoice No. INV-2041", "Invoice Date 10/01/2026"):  # A bill's own split never sees them (FR-171).
        assert key_of(text, invoice=False) is None


def test_sc161_step5_a_file_printing_one_invoice_number_on_each_page_splits_there_only_when_the_invoice_keys_apply():
    page = lambda number, due: [SimpleNamespace(id=f"page-{number}-layout-line-{index}", text=text) for index, text in enumerate(  # noqa: E731
        [f"Due Date {due}", f"Invoice Number INV-{number}", "Amount Due 10.00"], 1)]
    lines = [*page(1, "10/31/2026"), *page(2, "10/31/2026")]
    assert bill_split.bill_parts(lines).parts == [(0, 6)]
    assert bill_split.bill_parts(lines, invoice=True).parts == [(0, 3), (3, 6)]


def test_sc161_step6_invoices_are_never_duplicates_a_file_holding_one_of_the_three_counts_beside_the_file_of_three(pdf_store, local_model):
    run = multi_run(pdf_store, local_model)
    run.extract()
    expect_multi(run)
    page = rf.invoice_pages(2)  # INV-2042 alone: the second invoice's page, on its own.
    alone = started(pdf_store, local_model, page, name="alone.pdf")
    alone.__class__ = InvoiceRun
    alone.stub([alone.entry("Widget A", "Widget A", "26.00", quantity="3", unit_price="13.50"), alone.entry("Shipping", "Shipping", "6.00"),
                alone.entry("Sales Tax", "Sales Tax", "3.06", "tax_fee")], number="INV-2042", due="2026-11-07", due_text="11/07/2026",
               issued="2026-10-08", issued_text="10/08/2026")
    alone.extract()
    assert alone.record["review_status"] != "rejected" and alone.record["invoice"] is not None
    assert not [text for text in (*alone.notes, *alone.record["issues"]) if "repeats" in text or "same due date" in text]
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM receipts WHERE document_kind='bill' AND review_status!='rejected'").fetchone()[0] == 4
    assert spending(run.store, "2026-11-07", "2026-11-07") == 3206 * 2  # Both count: INV-2042 of the file of three and INV-2042 alone.
    assert_ledger_healthy(run.store)


# === SC-164 step 2 (4): INV-MULTI recorded as one undecided invoice by the previous version ====================================================

def test_sc164_4_inv_multi_recorded_as_one_invoice_by_the_previous_version_is_split_when_read_again(pdf_store, local_model, monkeypatch):
    run = started(pdf_store, local_model, rf.FIXTURES["INV-MULTI"](), name="previous.pdf")
    run.__class__ = InvoiceRun
    with monkeypatch.context() as patch:
        seed_one_document(run, patch)
    assert run.run["prompt_version"] == V58 and extraction.EXTRACTION_VERSION != V58
    [(segment, first_id, _)] = records_of(run)
    assert segment == 0 and segments_of(run) == []
    multi_stub(run)
    run.extract_again(force=False)
    assert run.run["prompt_version"] == extraction.EXTRACTION_VERSION
    expect_multi(run)
    ids = [receipt_id for _, receipt_id, _ in records_of(run)]
    assert ids[0] == first_id and len(set(ids)) == 3  # Segment 0 keeps its id; segments 1 and 2 are new.
    finished_multi(run)


# === SC-165: INV-MULTI determinism ===========================================================================================================

def engine_json(run):
    """The item engine's whole reading of the run's evidence, serialized (read twice, it is equal)."""
    return json.dumps(receipt_tables.read(run.evidence).reading, default=lambda value: getattr(value, "__dict__", str(value)), sort_keys=True)


def stable(rows):
    """A snapshot as the contract lists it (SC-165): a category split is deleted and written again by each publication, as before this change, so its own row id is
    left out and what it splits is compared."""
    return {**rows, "category_splits": [row[1:] for row in rows["category_splits"]]}


def test_sc165_inv_multi_a_second_run_on_the_same_reading_publishes_the_same_rows_notes_and_segments(pdf_store, local_model):
    run = multi_run(pdf_store, local_model)
    run.extract()
    expect_multi(run)
    first_asked, first_rows, first_engine = Counter(run.asked()), snapshot(run), engine_json(run)
    first_records = [(record["details"], record["issues"], [item["details"] for item in record["items"]]) for _, _, record in records_of(run)]
    assert (len(first_rows["receipts"]), len(first_rows["document_segments"])) == (3, 3) and first_rows["receipt_items"]
    multi_stub(run)  # The double pops its answers: the same ones again.
    run.extract_again()
    assert stable(snapshot(run)) == stable(first_rows)
    assert [(record["details"], record["issues"], [item["details"] for item in record["items"]]) for _, _, record in records_of(run)] == first_records
    assert Counter(run.asked()) == first_asked
    assert engine_json(run) == first_engine
    finished_multi(run)


# === Failure, retry, duplicate and restart variants (INV-MULTI) ================================================================================

def test_multi_retry_after_a_failed_run_publishes_nothing_and_extract_again_gives_the_clean_end_state(pdf_store, local_model):
    run = multi_run(pdf_store, local_model, failing=1)  # The summary of part 2 is a model error.
    extract_expecting(run, "failed")
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 0 and db.execute("SELECT count(*) FROM document_segments").fetchone()[0] == 0
    multi_stub(run)
    run.extract_again(force=False)
    expect_multi(run)
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 3 and db.execute("SELECT count(*) FROM document_segments").fetchone()[0] == 3
    finished_multi(run)


def test_multi_duplicate_capture_inv_multi_dropped_twice_is_one_file_and_three_invoices(pdf_store, local_model):
    inbox, store = pdf_store
    run = multi_run(pdf_store, local_model)
    make_pdf(inbox / "copy.pdf", rf.FIXTURES["INV-MULTI"]())
    assert store.job(inbox_scan(store))["counts"] == {"duplicate": 1, "unchanged": 1}  # The same bytes: a duplicate link, as today.
    run.extract()
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM blobs").fetchone()[0] == 1 and db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 3
    expect_multi(run)
    finished_multi(run)


def test_multi_restart_a_run_stopped_after_reading_and_before_publishing_is_read_again_to_the_clean_end_state(pdf_store, local_model, monkeypatch):
    run = multi_run(pdf_store, local_model)
    config = extraction.ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning")
    run_id, _ = run.extraction.enqueue(run.doc["id"], run.parse_id, config)

    def stopped(*args, **kwargs):
        raise KeyboardInterrupt  # The process stops: nothing catches it, so the run stays "running".

    with monkeypatch.context() as patch:
        patch.setattr(extraction.ExtractionService, "record", stopped)
        with pytest.raises(KeyboardInterrupt):
            run.extraction.run(run_id, Work.detached())
    assert run.extraction.get(run_id)["status"] == "running" and records_of(run) == []
    run.extraction.recover()  # On restart.
    assert run.extraction.get(run_id)["status"] == "interrupted"
    multi_stub(run)
    run.extract()
    expect_multi(run)
    finished_multi(run)


# === D-P9: invoice keys never change a file in which no part reads as an invoice ============================================================

def test_not_invoice_a_two_page_bill_printing_different_invoice_numbers_is_read_with_todays_parts(pdf_store, local_model):
    import bill_engine_fixtures as bf
    from test_bill_split import started_bills
    pages = bf.mini_pages(1, 1)
    for number, page in enumerate(pages, 1):
        page["items"] += bf.left(720, f"Invoice Number INV-500{number}")  # The invoice keys split the file; no part reads as an invoice.
    run = started_bills(pdf_store, local_model, pages, "two-pages.pdf")
    lines = run.blank_free()
    assert bill_split.bill_parts(lines).parts == [(0, len(lines))] and len(bill_split.bill_parts(lines, invoice=True).parts) == 2
    replies = run.answer([1, 1])  # Two parts classified and read; the file is then split again by today's rule and read as one.
    covered = run.covered()
    flags = [line.id in covered for line in lines]
    replies["BillSummary"].append(replies["BillSummary"][0])
    replies["BillLines"] += [{"line_items": []} for _ in range(1 + sum(first != second for first, second in zip(flags, flags[1:])))]
    run.extract()
    [(segment, _, record)] = run.bills()
    assert segment == 0 and run.segments() == [] and "segments" not in run.run["publication"]
    assert record["invoice"] is None and SPLIT_NOTE not in ((record["details"] or {}).get("notes", []))
    assert run.run["result"].get("split_notes", []) == []
    assert_ledger_healthy(run.store)
