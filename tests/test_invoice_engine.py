"""One text-PDF invoice read by the receipt/invoice item engine (specs/pdf-table-engine-receipts/test-contract.md), slice SL-06: SC-160 (a) - (d) and step 6, SC-155
steps 1 - 2 (INV-RATE, through the API's record) and SC-164 step 2 (3) (INV-TEXT recorded by the previous version). Files of several invoices (SC-161) are SL-07's.

Every file goes through the real services as tests/test_paystub_engine_record.py does: `make_pdf` into the Inbox, `capture`, `ReceiptService` (no vision call for text
pages), then `ExtractionService` with the contract's doubles (`local_model` by schema). Expected values are the contract's literals in tests/receipt_engine_fixtures.py,
never what the code produced. The model stubs classify the lines right and answer every amount wrong (STUB-INV-WRONG). The summary question's amounts are wrong but
printed: a summary amount must be printed where it is cited, or the question fails its citation check before Record sees it.
"""

import json
import re

from conftest import assert_ledger_healthy
from home_manager.documents import extraction
from home_manager.finance import receipt_tables
from home_manager.finance.ledger import Ledger
from home_manager.finance.tools import FinanceTools, PeriodInput
import receipt_engine_fixtures as rf
from test_extraction import MISSING
from test_paystub_engine_record import Run, no_network, started  # noqa: F401  (no_network is autouse: C-net)
from test_pdf import pdf_store  # noqa: F401

ENGINE = receipt_tables.read  # Kept here so a test that makes the engine fail still shapes the model double with the real one.
V58 = "typed-extraction-v58-tenders-every-receipt"
OCTOBER = PeriodInput(start="2026-10-01", end="2026-10-31")
FAILED_NOTE = "The item lines couldn't be read from the printed columns, so the reading's amounts were used; check them."
PRINTED_NO_TABLE = "Page {page}: no item table was found in the printed columns, so its amounts are the reading's; check them."


class InvoiceRun(Run):
    """One invoice fixture, read and then extracted through the real services, with the invoice doubles."""

    def runs(self):
        """The runs of evidence lines the engine covers with item rows, and the runs it doesn't, in file order: each is one model question."""
        covered = {line_id for table in ENGINE(self.evidence).adapted for line_id in [*(row.line_id for row in table.rows), *table.spans]}
        runs = []
        for line in self.lines:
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
