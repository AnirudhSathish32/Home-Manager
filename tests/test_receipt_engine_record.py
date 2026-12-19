"""Record uses the item engine for a receipt (specs/pdf-table-engine-receipts/test-contract.md), slice SL-03: SC-146 steps 3 - 5 and variants (b) - (f), SC-147
step 2, SC-148 record steps, SC-152, SC-153 (b), SC-156, SC-157 (a) and (b), SC-164 steps 1 and 2 for a receipt, SC-165 for a receipt (GROC-STRAY, ONLINE-WAS-EQ),
SC-169 steps 2 and 3 and the duplicate-capture variant for RC-GROC; slice SL-04: SC-149, SC-150, SC-151, SC-153 (a), SC-154, SC-155 step 3, SC-158 steps 1 - 4, SC-165
for ONLINE-QTY and the `shares_charge` tests; slice SL-05: SC-159 (several receipts in one file), SC-157 (c), and the RC-PAIR retry and concurrent-Extract
variants. Later slices add invoices (SL-06, SL-07) and held corrections (SL-08).

Every file goes through the real services as tests/test_paystub_engine_record.py does: `make_pdf` into the Inbox, `capture`, `ReceiptService` (no vision call for text
pages), then `ExtractionService` with the contract's doubles (`local_model` by schema). Expected values are the contract's literals in tests/receipt_engine_fixtures.py,
never what the code produced. The model stubs classify the rows right and answer every item amount, quantity and unit price wrong (STUB-GROC-WRONG,
STUB-ONLINE-WRONG). The summary question's amounts are wrong but printed: a summary amount must be printed where it is cited, or the question fails its citation check
before Record sees it (so the contract's `subtotal 60.18` is answered `61.92`, the total's printed value, and so on). The item questions' amounts are not checked on
a line the engine covers, so they are wrong as the contract writes them.

SL-04 adds what a receipt's printed columns decide beside its items: the summary charge item (RC-ONLINE's `Shipping`, RC-DINE's `Delivery Fee`) and the total
check that names it, money off and its signs, line totals worked out, a unit price with more decimals than cents, tax lines citing their amount's word, and the
shares that count a summary charge (the `shares_charge` tests, hand-worked).

The double answers each question with the entries whose cited line is in that question's lines (one question is a run of lines the engine covers with item rows, or
a run it doesn't), so a fixture's chunking needs no hand-written order.
"""

from collections import Counter
import json
import logging
import re

import pytest

from conftest import assert_ledger_healthy, inbox_scan
from home_manager.core.jobs import Work
from home_manager.documents import extraction
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.documents.receipt_service import ReceiptService
from home_manager.finance import document_traces, receipt_tables
from home_manager.finance.ledger import Ledger
from home_manager.finance.provenance import provenance_for
import receipt_engine_fixtures as rf
from test_extraction import MISSING
from test_paystub_engine_record import Run, no_network, started  # noqa: F401  (no_network is autouse: C-net)
from test_pdf import make_pdf, pdf_store  # noqa: F401
from test_receipt_tax_codes import shares_of

ENGINE = receipt_tables.read  # Kept here so a test that makes the engine fail still shapes the model double with the real one.
V58 = "typed-extraction-v58-tenders-every-receipt"
PRINTED_NO_TABLE = "Page {page}: no item table was found in the printed columns, so its amounts are the reading's; check them."
FAILED_NOTE = "The item lines couldn't be read from the printed columns, so the reading's amounts were used; check them."
DATE = "2026-10-20"
NO_DETAILS = {"tax_lines": [], "tax_legend": [], "tenders": []}


class ReceiptRun(Run):
    """One fixture, read and then extracted through the real services, with the receipt doubles."""

    scope = None  # A file of several receipts: the ids of the lines of the receipt a stub is being built for (None: the whole file).

    @property
    def pool(self):
        return self.lines if self.scope is None else [line for line in self.lines if line.id in self.scope]

    def runs(self):
        """The runs of evidence lines the engine covers with item rows, and the runs it doesn't, in file order: each is one model question."""
        found = ENGINE(self.evidence)
        if self.scope is not None:  # One receipt of a file holding several: the engine rows of the lines it lies in (FR-167).
            found = receipt_tables.for_lines(found, self.scope)
        covered = {line_id for table in found.adapted for line_id in [*(row.line_id for row in table.rows), *table.spans]}
        runs = []
        for line in self.pool:
            if not runs or (line.id in covered) != runs[-1][0]:
                runs.append([line.id in covered, []])
            runs[-1][1].append(line.id)
        return runs

    def nth(self, text, number=1):
        """The number-th evidence line starting with the text."""
        found = [line for line in self.pool if line.text.startswith(text)] or [line for line in self.pool if text in line.text]
        return found[number - 1]

    def at(self, text, label=None, quote=None, number=1):
        """Evidence citing the line starting with `label` (default: `text`); quote: what is quoted (default: the whole line)."""
        line = self.nth(label or text, number)
        return [{"line_id": line.id, "quote": quote or line.text}]

    def value(self, text, label=None, quote=None, number=1):
        return {"value": text, "status": "proposed", "evidence": self.at(text, label, quote, number)}

    def item(self, description, label, total=None, also=(), **fields):
        """A model row citing the line that starts the row (and the lines `also`: (a line's start, which of the lines starting so)): a row's own fields default to
        null (the engine's cells decide them)."""
        evidence = [*self.at(label), *[cite for start, number in also for cite in self.at(start, number=number)]]
        return {"description": description, "product_code": None, "quantity": None, "unit_price": None, "line_total": total, "discount": None, "taxed": None,
                "tax_code": None, "returned": None, "evidence": evidence, **fields}

    def printed(self, text, number=1):
        """A value citing the number-th line that ends with the amount (a line that is the amount alone, or a label and its amount joined), for a fixture whose
        reading splits a label from its amount."""
        found = [line for line in self.pool if re.search(rf"(^|\s){re.escape(text)}$", line.text.strip())][number - 1]
        return {"value": text, "status": "proposed", "evidence": [{"line_id": found.id, "quote": text}]}

    def header(self, merchant, summary=None, **fields):
        """The summary answer: the merchant (cited on its line), a date, USD printed in the footer, and the given fields (a name to a ready answer)."""
        answer = {name: MISSING for name in ("merchant", "purchase_date", "currency", "subtotal", "tax", "tip", "total")}
        footer = next((line for line in self.pool if line.text.startswith("This receipt")), None)  # A part cut off before the footer prints no currency.
        answer.update(merchant=self.value(merchant, merchant), purchase_date=self.value(DATE, merchant, merchant))
        if footer is not None:
            answer["currency"] = {"value": "USD", "status": "proposed", "evidence": [{"line_id": footer.id, "quote": "US dollars"}]}
        answer.update(fields)
        return {**answer, **(summary or {})}

    def stub(self, kind, merchant, items, summary=None, final=None, category="groceries", classify=None, single=False, categories=None, **fields):
        """The contract's `local_model` by schema: the classification citing the merchant line, the summary (`fields` and `summary` replace the answer's fields),
        the identity, the description, no rewards, and the items of each run (the entries whose first cited line is in the run). final: how many items the
        recorded receipt holds (the description's one category each)."""
        form = {"grocery": "ReceiptGrocerySummary", "dining": "ReceiptDiningSummary", "fuel": "ReceiptFuelSummary"}.get(kind, "ReceiptSummary")
        rows = "GroceryItems" if kind == "grocery" else "Items"
        header = self.header(merchant, summary, **fields)
        issuer = self.value(merchant, merchant)
        runs = self.runs()
        self.local_model["by_schema"] = {
            "Classification": [{"document_type": "receipt", "evidence": self.at(classify or merchant), "issuer": issuer, "document_date": MISSING,
                                "receipt_kind": kind, "receipt_kind_evidence": self.at(classify or merchant)}],
            form: [header], "ReceiptIdentity": [{"seller": issuer, "seller_basis": "printed", "location": MISSING}],
            rows: [{"items": list(items)}] if single else [{"items": [entry for entry in items if entry["evidence"][0]["line_id"] in ids]} for _, ids in runs],
            "PurchaseDescription": [{"description": None, "category": category, "recurrence": None, "item_categories": categories or [category] * (final if final is not None else len(items))}],
            "Rewards": [{"rewards": []}]}
        self.questions = 1 if single else len(runs)
        self.before = len(self.local_model["requests"])

    def requests(self, schema):
        """This run's requests for a schema, as the model saw them: the lines and the reported tables."""
        return [json.loads(request["messages"][1]["content"]) for request in self.local_model["requests"][self.before:]
                if request["response_format"]["json_schema"]["name"] == schema]

    @property
    def record(self):
        return Ledger(self.store).record("receipt", self.run["publication"]["id"])

    @property
    def notes(self):
        """The receipt's own notes (`details_json[receipt_kind]["notes"]`), where C-note reads them."""
        return (self.record["details"] or {}).get("notes", [])

    @property
    def guesses(self):
        return (self.record["details"] or {}).get("guesses", [])

    def extract_again(self, force=True):
        self.before = len(self.local_model["requests"])
        return self.extract(force=force)


def started_as(run):
    run.__class__ = ReceiptRun
    return run


GROC_TAXES = [("T", "$12.99", "T = GA TAX", "1.01"), ("B", "$46.19", "B = GA TAX", "1.73")]
GROC_VALUES = {"GROC-SUB": ("59.28", "61.92"), "GROC-WEIGHT": ("18.64", "19.89")}  # (the printed subtotal, the printed total) by fixture; RC-GROC's is the default.
GROC_LABELS = ("071057174 RUFFLES", "211180042 LITLE VEGET", "07200120 WATER FILTER")


def tax_lines(run, taxes=GROC_TAXES, wrong=None):
    """The model's tax lines, each citing its printed line and its amount's line; wrong: the amounts the model gives instead (STUB-GROC-WRONG's), which the
    printed tax lines the engine matches them to replace."""
    return [{"code": code, "rate": "7.75000", "taxable_amount": taxable, "amount": wrong[number] if wrong else amount, "evidence": [*run.at(label), *run.at(amount)]}
            for number, (code, taxable, label, amount) in enumerate(taxes)]


def tender(run, amount="61.92", four="4821", label="VISA ****4821", number=2):
    """The model's card tender, citing its label line and its amount's line (the number-th line starting with the amount; None: the label line holds it)."""
    return {"tender_type": "card", "amount": amount, "last_four": four, "evidence": [*run.at(label), *(run.at(amount, number=number) if number else [])]}


def groc_stub(run, name="RC-GROC", items=None, wrong=True, extra=(), taxes=GROC_TAXES, paid="61.92", **options):
    """The model double for RC-GROC (or a variant). wrong: STUB-GROC-WRONG (codes and tax codes empty, every item amount 1.00 too high, Little Veg 9 at 4.66; the
    summary amounts wrong but printed, the tax lines matched to the printed ones by the line they cite) or STUB-GROC (classes and codes right, no amounts)."""
    subtotal, total = GROC_VALUES.get(name, ("59.18", "61.92"))
    if items is None:
        entries = rf.STUB_GROC_WRONG["items"] if wrong else rf.STUB_GROC["items"]
        items = []
        for (description, code, tag), label, amount in zip(entries, GROC_LABELS, rf.STUB_GROC_WRONG["amounts"]):
            fields = {"product_code": code, "tax_code": tag}
            if wrong and description == "Little Veg":
                fields.update(quantity=rf.STUB_GROC_WRONG["little_veg"][0], unit_price=rf.STUB_GROC_WRONG["little_veg"][1])
            items.append(run.item(description, label, amount if wrong else None, **fields))
    # Wrong but printed: the subtotal is the total's printed value, the total the subtotal's, the tax the savings' (a summary amount must be printed where cited).
    wrong_taxes = [amount for _, amount in rf.STUB_GROC_WRONG["tax_lines"]] if wrong and taxes is GROC_TAXES else None
    summary = {"subtotal": run.value(total), "total": run.value(subtotal), "tax": run.value("3.00"), "tax_lines": tax_lines(run, taxes, wrong_taxes),
               "tenders": [tender(run, paid) if not wrong else tender(run, rf.STUB_GROC_WRONG["tender"][1], number=None)]}
    run.stub("grocery", "SYNTH MART", [*items, *extra], summary, final=options.pop("final", len(items)), **options)


def groc(pdf_store, local_model, name="RC-GROC", extract=True, shuffle=None, **options):
    """RC-GROC (or a variant) read, stubbed and extracted: (the run, its C-docs fingerprint from before)."""
    run = started_as(started(pdf_store, local_model, rf.FIXTURES[name](), shuffle=shuffle))
    before = run.fingerprint()
    groc_stub(run, name, **options)
    if extract:
        run.extract()
    return run, before


ONLINE_LABELS = ("USB-C Cable 2m", "Wireless Mouse", "Desk Lamp")


def online_stub(run, wrong=True, items=None, extra=(), final=None, total="84.05", **options):
    """The model double for RC-ONLINE (or a variant). wrong: STUB-ONLINE-WRONG (every item amount, quantity and unit price wrong; the summary amounts wrong but
    printed) or STUB-ONLINE (classes and amounts right). `Shipping` is not listed: the engine records it from its anchor (FR-162); the description's answer holds
    one category for it."""
    if items is None:
        wrong_items = rf.STUB_ONLINE_WRONG
        items = [run.item(label, label, wrong_items["amounts"][number] if wrong else rf.ONLINE_ROWS[number][3], taxed=True,
                          quantity=wrong_items["quantities"][number] if wrong else rf.ONLINE_ROWS[number][1],
                          unit_price=wrong_items["unit_prices"][number] if wrong else rf.ONLINE_ROWS[number][2]) for number, label in enumerate(ONLINE_LABELS)]
    paid = tender(run, total, label="Paid with Visa ending 4821", number=None)
    summary = {"subtotal": run.value(total, "Order Total"), "total": run.value("80.96", "Subtotal"), "tax": run.value("5.99", "Shipping"),
               "order_discount": run.value("5.10", "Tax"), "tenders": [paid]}
    if not wrong:
        summary = {"subtotal": run.value("80.96", "Subtotal"), "total": run.value(total, "Order Total"), "tax": run.value("5.10", "Tax"),
                   "order_discount": run.value("8.00", "Discounts", quote="-8.00"), "tenders": [paid]}
    run.stub("general", "SYNTH SHOP ONLINE", [*items, *extra], summary, final=final if final is not None else len(items) + 1, category="electronics", **options)


def online(pdf_store, local_model, name="RC-ONLINE", extract=True, **options):
    """RC-ONLINE (or a variant) read, stubbed and extracted: (the run, its C-docs fingerprint from before)."""
    run = started_as(started(pdf_store, local_model, rf.FIXTURES[name]()))
    before = run.fingerprint()
    online_stub(run, **options)
    if extract:
        run.extract()
    return run, before


# --- Shared checks (the contract's "Shared checks") ---------------------------------------------------------------------------------

def items_of(record, *more):
    """C-items: (description, line_total_minor) by position, then the more fields named (each from the record's item)."""
    return [(item["description"], item["line_total_minor"], *[item[name] for name in more]) for item in record["items"]]


def auto(record):
    """C-auto."""
    assert record["review_status"] == "verified" and record["issues"] == [], record["issues"]


def reasons(record, *facts):
    """C-reason: exactly one issue holds every fact, and the receipt waits in To check."""
    assert len([issue for issue in record["issues"] if all(fact in issue for fact in facts)]) == 1, (facts, record["issues"])
    assert record["review_status"] == "needs_review"


def no_feature_review(record):
    """C-no-feature-review: no issue about a column, a guess, an unplaced or unclassified line, an item table, a line total worked out or a native row."""
    words = ("column", "guess", "unplaced", "unclassified", "item table", "worked out", "native source", "native table row", "several native")
    assert [issue for issue in record["issues"] if "PDF layout needs review" not in issue and any(word in issue.lower() for word in words)] == []


def noted(run, *facts):
    """C-note: a note of the receipt holds every fact, and no issue does."""
    assert [note for note in run.notes if all(fact in note for fact in facts)], (facts, run.notes)
    assert [issue for issue in run.record["issues"] if all(fact in issue for fact in facts)] == [], facts


def not_anchoring(run):
    """C-no-anchoring-notes (SC-153 step 3): no anchoring note on an engine page, in the issues or the notes."""
    for text in [*run.record["issues"], *run.notes]:
        for forbidden in ("no unambiguous native source column", "native table row(s) were not accounted for", "A row cites several native table rows"):
            assert forbidden not in text, text


def no_grid(run):
    """C-no-grid: every table a request after the classification carried is the item engine's, never the reader's printed grid."""
    for schema in ("ReceiptSummary", "ReceiptGrocerySummary", "ReceiptDiningSummary", "Items", "GroceryItems"):
        for request in run.requests(schema):
            assert all("-layout-table-" not in table["table_id"] for table in request.get("reported_tables", [])), request["reported_tables"]


def planned_questions(run, rows="Items"):
    """C-model-calls: the stubs were asked the classification once, the summary once and one question per run of lines, nothing more from the engine."""
    asked = Counter(run.asked())
    assert asked["Classification"] == 1 and asked[rows] == run.questions
    assert sum(asked.values()) == run.questions + 5  # Classification, summary, identity, description, rewards.


def money_is_integer(run):
    """C-money: the amounts and every item's amount and unit price are integers or null, in USD; the details' minor values are integers."""
    receipt_id = run.run["publication"]["id"]
    with run.store.connection() as db:
        row = db.execute("SELECT typeof(subtotal_minor),typeof(tax_minor),typeof(total_minor),currency,details_json,receipt_kind FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        assert {row[0], row[1], row[2]} <= {"integer", "null"} and row[3] == "USD"
        assert {kind for (kind,) in db.execute("SELECT typeof(line_total_minor) FROM receipt_items WHERE receipt_id=?", (receipt_id,))} <= {"integer", "null"}
        assert {kind for (kind,) in db.execute("SELECT typeof(unit_price_minor) FROM receipt_items WHERE receipt_id=?", (receipt_id,))} <= {"integer", "null"}
    for name, detail in (json.loads(row[4]).get(row[5]) or {}).items():
        if isinstance(detail, dict) and "minor" in detail:
            assert isinstance(detail["minor"], int), name


def finished(run, before=None):
    """What every record test ends with: C-docs, C-money, C-no-anchoring-notes and C-ledger."""
    if before is not None:
        assert run.fingerprint() == before
    money_is_integer(run)
    not_anchoring(run)
    assert_ledger_healthy(run.store)


def expect_groc(run, shares=True):
    """EXP-GROC (C-items, the amounts, the tax lines, the tender, C-shares, no unplaced note, C-auto)."""
    record, exp = run.record, rf.EXP_GROC
    assert items_of(record) == exp["items"]
    assert [item["product_code"] for item in record["items"]] == exp["codes"]
    assert [item["tax_code"] for item in record["items"]] == exp["tax_codes"]
    assert [item["taxed"] for item in record["items"]] == [True] * 3
    little = record["items"][1]
    assert (little["quantity"], little["unit_price_minor"]) == ("10", 419)
    assert [(item["quantity"], item["unit_price_minor"]) for item in (record["items"][0], record["items"][2])] == [(None, None)] * 2
    assert (record["subtotal_minor"], record["tax_minor"], record["total_minor"], record["tip_minor"]) == (exp["subtotal"], exp["tax"], exp["total"], exp["tip"])
    assert [(line["code"], line["amount_minor"]) for line in record["tax_lines"]] == exp["tax_lines"]
    assert [(entry["minor"], entry["last_four"]) for entry in record["details"]["tenders"]] == [(6192, "4821")]
    if shares:
        assert shares_of(run.store, run.run["publication"]["id"])[0] == exp["shares"] and [item["share_minor"] for item in record["items"]] == exp["shares"]
    assert [note for note in run.notes if "wasn't placed in any column" in note] == []
    auto(record)


# === SC-146: every amount from its printed cell (RC-GROC) =====================================================================

def test_sc146_every_amount_is_its_printed_cell_although_the_model_was_wrong_everywhere(pdf_store, local_model):
    run, before = groc(pdf_store, local_model)
    expect_groc(run)
    assert run.run["prompt_version"] == extraction.EXTRACTION_VERSION == "typed-extraction-v61-no-printed-grid" != V58
    assert run.guesses == []
    no_grid(run)
    planned_questions(run, "GroceryItems")
    finished(run, before)


def test_sc146_step4_the_item_question_carries_the_engines_cells_and_no_printed_grid(pdf_store, local_model):
    run, _ = groc(pdf_store, local_model)
    shown = [table for request in run.requests("GroceryItems") for table in request.get("reported_tables", [])]
    assert [table["table_id"] for table in shown] == ["page-1-items-1"]
    table = shown[0]
    assert table["source"] == "pdf_text" and table["roles"] == {"1": "line_total"}
    assert [[cell["text"] for cell in row["cells"]] for row in table["rows"]] == [["RUFFLES", "4.29"], ["LITLE VEGET", "41.90"], ["WATER FILTER", "12.99"]]
    no_grid(run)


def test_sc146_step5_a_stub_listing_the_printed_total_lines_gets_no_item_for_them(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-GROC"]()))
    extra = [run.item("TOTAL SAVINGS", "TOTAL SAVINGS", "3.00"), run.item("Regular Price", "Regular Price", "15.99"), run.item("Visa", "VISA ****4821", "61.92"),
             run.item("Change", "CHANGE DUE", "0.00")]
    items = [run.item(description, label, amount, product_code=code, tax_code=tag) for (description, code, tag), label, amount in
             zip(rf.STUB_GROC["items"], GROC_LABELS, (None, None, None))]
    summary = {"subtotal": run.value("59.18"), "total": run.value("61.92"), "tax_lines": tax_lines(run), "tenders": [tender(run)]}
    run.stub("grocery", "SYNTH MART", [*items, *extra], summary, final=3)
    run.extract()
    assert items_of(run.record) == rf.EXP_GROC["items"]
    noted(run, "TOTAL SAVINGS", "printed total")
    noted(run, "Regular Price", "printed under", "WATER FILTER")
    noted(run, "Visa", "printed total")
    noted(run, "Change", "printed total")
    expect_groc(run)


def test_sc146_b_marks_joined_to_their_amounts_are_never_part_of_the_amount_or_the_label(pdf_store, local_model):
    run, before = groc(pdf_store, local_model, name="GROC-JOINED")
    expect_groc(run)
    assert [item["description"] for item in run.record["items"]] == ["Ruffles", "Little Veg", "Water Filter"]
    finished(run, before)


def test_sc146_c_a_weight_line_gives_the_weight_unit_and_price_per_weight_and_the_code(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["GROC-WEIGHT"]()))
    items = [run.item("Ruffles", "071057174 RUFFLES", "5.29", tax_code="BF", product_code="071057174"),
             run.item("Bananas", "4011 BANANAS", "2.36", weight="9.99", weight_unit="kg", price_per_weight="1.00"),
             run.item("Water Filter", "07200120 WATER FILTER", "13.99", tax_code="T", product_code="07200120")]
    taxes = [("T", "$12.99", "T = GA TAX", "1.01"), ("B", "$5.65", "B = GA TAX", "0.24")]
    summary = {"subtotal": run.value("19.89"), "total": run.value("18.64"), "tax": run.value("3.00"), "tax_lines": tax_lines(run, taxes), "tenders": [tender(run, "19.89")]}
    run.stub("grocery", "SYNTH MART", items, summary, final=3)
    run.extract()
    record = run.record
    assert items_of(record, "product_code") == [("Ruffles", 429, "071057174"), ("Bananas", 136, "4011"), ("Water Filter", 1299, "07200120")]
    weights = {name: record["items"][1]["details"][name] for name in ("weight", "price_per_weight")}
    assert (weights["weight"]["text"], weights["weight"]["unit"], weights["price_per_weight"]["text"]) == ("2.31", "lb", "0.59")
    assert (record["subtotal_minor"], record["tax_minor"], record["total_minor"]) == (1864, 125, 1989)
    assert [(line["code"], line["amount_minor"]) for line in record["tax_lines"]] == [("T", 101), ("B", 24)]
    auto(record)
    finished(run)


def test_sc146_d_a_count_line_that_does_not_make_the_amount_is_an_unplaced_line_and_gives_no_quantity(pdf_store, local_model):
    run, before = groc(pdf_store, local_model, name="GROC-COUNT-BAD")
    record = run.record
    assert items_of(record) == rf.EXP_GROC["items"]
    assert (record["items"][1]["quantity"], record["items"][1]["unit_price_minor"]) == (None, None)
    noted(run, "Page 1", "10 @ 4.29 ea")
    assert run.guesses == []
    no_feature_review(record)
    auto(record)
    finished(run, before)


def test_sc146_e_a_priced_line_in_no_column_is_an_unplaced_note_and_changes_nothing_else(pdf_store, local_model):
    run, before = groc(pdf_store, local_model, name="GROC-STRAY")
    assert items_of(run.record) == rf.EXP_GROC["items"]
    noted(run, "Page 1", "Bottle return slip")
    no_feature_review(run.record)
    auto(run.record)
    finished(run, before)


def test_sc146_f_a_shuffled_content_stream_reads_the_same_receipt(pdf_store, local_model):
    run, before = groc(pdf_store, local_model, shuffle=3)
    expect_groc(run)
    finished(run, before)


# === SC-147: headings are never required =====================================================================================

@pytest.mark.parametrize("name", ["RC-ONLINE", "ONLINE-ODD", "ONLINE-SWAP"])
def test_sc147_every_goods_row_comes_from_its_printed_cells_with_or_without_heading_words(pdf_store, local_model, name):
    run, before = online(pdf_store, local_model, name)
    record = run.record
    assert items_of(record, "quantity", "unit_price_minor") == [("USB-C Cable 2m", 1598, "2", 799), ("Wireless Mouse", 2499, "1", 2499), ("Desk Lamp", 3999, "1", 3999),
                                                                ("Shipping", 599, None, None)]
    assert (record["subtotal_minor"], record["discount_minor"], record["tax_minor"], record["total_minor"], record["tip_minor"]) == (8096, 800, 510, 8405, None)
    assert [(entry["minor"], entry["last_four"]) for entry in record["details"]["tenders"]] == [(8405, "4821")]
    assert [bool((item["details"] or {}).get("summary_charge")) for item in record["items"]] == [False, False, False, True]
    assert run.guesses == []
    auto(record)
    no_feature_review(record)
    no_grid(run)
    planned_questions(run)
    finished(run, before)


# === SC-148: a "was" price column is other ===================================================================================

def test_sc148_a_a_was_column_is_never_an_amount_a_quantity_or_a_unit_price(pdf_store, local_model):
    run, before = online(pdf_store, local_model, "ONLINE-WAS", wrong=False)
    record = run.record
    assert items_of(record, "quantity", "unit_price_minor") == [("USB-C Cable 2m", 1598, "2", 799), ("Wireless Mouse", 2499, "1", 2499), ("Desk Lamp", 3999, "1", 3999),
                                                                ("Shipping", 599, None, None)]
    was = {999, 2999, 4999}
    assert not {value for item in record["items"] for value in (item["line_total_minor"], item["unit_price_minor"])} & was
    assert run.guesses == []
    no_feature_review(record)
    finished(run, before)


def test_sc148_b_two_columns_that_both_fit_take_the_right_most_with_a_guess_and_a_note(pdf_store, local_model):
    run, before = online(pdf_store, local_model, "ONLINE-WAS-EQ", wrong=False)
    record = run.record
    assert items_of(record) == rf.EXP_ONLINE["items"]
    assert [guess["kind"] for guess in run.guesses] == ["item_column"]
    noted(run, "Page 1", "right-most")
    assert run.guesses[0]["text"] in run.notes
    no_feature_review(record)
    finished(run, before)


# === SC-152: matching model lines to engine rows =============================================================================

def test_sc152_a_a_printed_row_the_model_missed_is_added_and_a_total_it_listed_is_left_out(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-ONLINE"]()))
    wrong = rf.STUB_ONLINE_WRONG
    items = [run.item("USB-C Cable 2m", "USB-C Cable 2m", wrong["amounts"][0], quantity="3", unit_price="8.99", taxed=True),
             run.item("Desk Lamp", "Desk Lamp", wrong["amounts"][2], taxed=True), run.item("Subtotal", "Subtotal", "80.96")]
    summary = {"subtotal": run.value("80.96", "Subtotal"), "total": run.value("84.05", "Order Total"), "tax": run.value("5.10", "Tax")}
    run.stub("general", "SYNTH SHOP ONLINE", items, summary, final=4, category="electronics")
    run.extract()
    record = run.record
    assert items_of(record, "quantity", "unit_price_minor", "taxed") == [("USB-C Cable 2m", 1598, "2", 799, True), ("Wireless Mouse", 2499, "1", 2499, None),
                                                                      ("Desk Lamp", 3999, "1", 3999, True), ("Shipping", 599, None, None, None)]
    assert record["items"][1]["category"] in (None, "")
    noted(run, "Subtotal", "printed total")
    noted(run, "Wireless Mouse")
    assert [guess["kind"] for guess in run.guesses] == ["unclassified_row"]
    assert [issue for issue in record["issues"] if "Item line totals" in issue] == []
    auto(record)
    no_feature_review(record)
    finished(run)


def test_sc152_b_two_model_lines_on_one_printed_row_keep_the_first_with_a_note(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-ONLINE"]()))
    items = [run.item(label, label, rf.ONLINE_ROWS[number][3]) for number, label in enumerate(ONLINE_LABELS)] + [run.item("Desk Lamp", "Desk Lamp", "39.99")]
    run.stub("general", "SYNTH SHOP ONLINE", items, {"subtotal": run.value("80.96", "Subtotal")}, final=4, category="electronics")
    run.extract()
    assert items_of(run.record) == rf.EXP_ONLINE["items"]
    auto(run.record)
    noted(run, "Two items were read from", "Desk Lamp", "first was kept")
    finished(run)


def test_sc152_c_a_line_citing_a_line_that_does_not_print_its_amount_is_left_out_with_a_note(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-ONLINE"]()))
    items = [run.item(label, label, rf.ONLINE_ROWS[number][3]) for number, label in enumerate(ONLINE_LABELS)] + [run.item("Gift wrap", "Order #4401304", "3.00")]
    run.stub("general", "SYNTH SHOP ONLINE", items, {"subtotal": run.value("80.96", "Subtotal")}, final=4, category="electronics")
    run.extract()
    assert items_of(run.record) == rf.EXP_ONLINE["items"]
    noted(run, "Gift wrap", "left out")
    finished(run)


# === SC-153 (b) and step 3's helper ==========================================================================================

def test_sc153_b_a_misprinted_subtotal_fails_both_checks_with_todays_wording_and_every_item_is_kept(pdf_store, local_model):
    run, before = groc(pdf_store, local_model, name="GROC-SUB", wrong=False)
    record = run.record
    assert items_of(record) == rf.EXP_GROC["items"] and record["subtotal_minor"] == 5928
    reasons(record, "Item line totals (59.18 USD) do not equal the subtotal (59.28 USD).")
    reasons(record, "Subtotal, tax and tip (62.02 USD) do not equal the total (61.92 USD).")
    assert len(record["issues"]) == 2
    no_feature_review(record)
    finished(run, before)


# === SC-169: whole-number currency and long codes ============================================================================

def test_sc169_a_whole_yen_columns_and_thirteen_digit_codes(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-JPY"]()))
    items = [run.item("Onigiri", "4901234567890 ONIGIRI", "160"), run.item("Green Tea", "4901234567891 GREEN TEA", "130")]
    summary = {"subtotal": run.value("297", "TOTAL", quote="297"), "total": run.value("270", "SUBTOTAL", quote="270"), "tax": run.value("27", "TAX", quote="27"),
               "currency": {"value": "JPY", "status": "proposed", "evidence": [{"line_id": run.nth("Currency JPY").id, "quote": "JPY"}]}}
    run.stub("general", "SYNTH KONBINI", items, summary, final=2)
    run.extract()
    record = run.record
    assert items_of(record, "product_code") == [("Onigiri", 150, "4901234567890"), ("Green Tea", 120, "4901234567891")]
    assert (record["currency"], record["subtotal_minor"], record["tax_minor"], record["total_minor"]) == ("JPY", 270, 27, 297)
    auto(record)


def test_sc169_c_whole_numbers_that_make_the_subtotal_are_money_in_dollars_too(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["SMALL-WHOLE"]()))
    items = [run.item("Coffee", "COFFEE", "5"), run.item("Muffin", "MUFFIN", "4")]
    summary = {"subtotal": run.value("7", "SUBTOTAL"), "total": run.value("8", "TOTAL"), "tax": run.value("1", "TAX")}
    run.stub("general", "SYNTH CAFE", items, summary, final=2)
    run.extract()
    record = run.record
    assert items_of(record) == [("Coffee", 400), ("Muffin", 300)]
    assert (record["subtotal_minor"], record["tax_minor"], record["total_minor"]) == (700, 100, 800)
    auto(record)


# === SC-156: pages with no item table ========================================================================================

def started_file(pdf_store, local_model, write, name="flat.pdf"):
    """A PDF written by `write(path)` into the Inbox, captured and read by the real reader (no model call)."""
    inbox, store = pdf_store
    write(inbox / name)
    inbox_scan(store)
    doc = next(item for item in store.documents()["items"] if item["relative_path"].endswith(name))
    service = ReceiptService(store)
    asked = len(local_model["requests"])
    parse_id, _ = service.enqueue(doc["id"], vision=local_model["config"])
    service.run(parse_id, Work.detached())
    assert service.get(parse_id)["status"] == "succeeded", service.get(parse_id)["error"]
    assert len(local_model["requests"]) == asked
    return ReceiptRun(store, service, local_model, parse_id, doc)


@pytest.mark.parametrize("index", [0, 1])
def test_sc156_a_the_flat_text_receipts_read_as_before_with_a_note_per_page(pdf_store, local_model, index):
    from evals import synthetic
    import receipt_engine_baseline as baseline
    document = baseline.flat_receipts()[index]
    expected = json.loads(baseline.TARGET.read_text())["receipts"][index]
    run = started_file(pdf_store, local_model, lambda path: synthetic.write_pdf(synthetic.pages(document), path))
    before = run.fingerprint()
    assert [line.text for line in run.lines] == expected["lines"]
    ids = [line.id for line in run.lines]
    replies = baseline.with_ids(baseline.replies_for(document, expected["lines"]), ids)
    run.local_model["by_schema"] = {name: list(reply) for name, reply in replies.items()}
    run.local_model.pop("outputs", None)
    run.before = len(local_model["requests"])
    run.extract()
    record = run.record
    assert [{name: item.get(name) for name in ("description", "line_total_minor", "quantity", "unit_price_minor", "product_code", "tax_code", "discount_minor", "category")}
            for item in record["items"]] == expected["items"]
    assert {name: record[name] for name in expected["amounts"]} == expected["amounts"]
    assert record["issues"] == expected["issues"] and record["review_status"] == expected["review_status"]
    noted(run, PRINTED_NO_TABLE.format(page=1))
    assert run.guesses == []
    finished(run, before)


def test_sc156_b_a_page_with_no_table_is_noted_and_its_item_is_the_models_when_printed_where_it_cites(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-SMALL-2P"]()))
    items = [run.item("Coffee", "COFFEE", "5.50"), run.item("Muffin", "MUFFIN", "4.25"),
             run.item("Bottled Water", "Also on this order", "1.00", evidence=run.at("Also on this order", quote="one bottled water at 1.00."))]
    run.stub("general", "SYNTH CAFE", items, {"subtotal": run.value("8.75", "SUBTOTAL"), "total": run.value("9.39", "TOTAL"), "tax": run.value("0.64", "TAX")},
             final=3, category="dining")
    run.extract()
    record = run.record
    assert items_of(record) == [("Coffee", 450), ("Muffin", 325), ("Bottled Water", 100)]
    assert (record["subtotal_minor"], record["tax_minor"], record["total_minor"]) == (875, 64, 939)
    noted(run, PRINTED_NO_TABLE.format(page=2))
    assert [note for note in run.notes if "Page 1" in note] == []
    auto(record)
    finished(run)


def test_sc156_c_a_reading_saved_without_layout_is_read_like_a_photographed_receipt(pdf_store, local_model, monkeypatch):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-GROC"]()))
    original = extraction.read_result

    def without_layout(value):
        result = original(value)
        for page in result.pages:
            page.layout = None
        return result
    monkeypatch.setattr(extraction, "read_result", without_layout)
    run.evidence = without_layout(run.service.get(run.parse_id)["result"])
    run.lines = list(extraction.evidence_lines(run.evidence))

    def printed(label):  # The model's amount: the number the cited plain line prints last.
        return re.findall(r"\d[\d,]*\.\d{2}", run.nth(label).text)[-1]
    items = [run.item(description, label, printed(label), product_code=code, tax_code=tag, quantity="10" if description == "Little Veg" else None,
                      unit_price="4.19" if description == "Little Veg" else None, also=[("10 @ 4.19", 1)] if description == "Little Veg" else ())
             for (description, code, tag), label in zip(rf.STUB_GROC["items"], GROC_LABELS)]
    taxes = [{"code": code, "rate": "7.75000", "taxable_amount": taxable, "amount": amount, "evidence": run.at(label)}
             for code, taxable, label, amount in GROC_TAXES]
    summary = {"subtotal": run.value("59.18", "SUBTOTAL"), "total": run.value("61.92", "TOTAL"), "tax_lines": taxes}
    run.stub("grocery", "SYNTH MART", items, summary, final=3)
    run.extract()
    record = run.record
    assert items_of(record) == rf.EXP_GROC["items"] and [item["product_code"] for item in record["items"]] == rf.EXP_GROC["codes"]
    assert (record["subtotal_minor"], record["total_minor"]) == (5918, 6192)
    assert [note for note in run.notes if note.startswith("Page ")] == []  # No page note: the reading has no layout to read.
    no_grid(run)
    finished(run)


# === SC-157: engine failure ==================================================================================================

def fault(monkeypatch):
    def raises(*args, **kwargs):
        raise RuntimeError("injected engine fault")
    monkeypatch.setattr(receipt_tables, "read", raises)


def printed_groc_stub(run):
    """The model's own reading of RC-GROC, every amount right and printed in the lines the row cites (the engine's cells are not there to decide them)."""
    amounts = [("4.29 BF", "4.29"), ("41.90 BF", "41.90"), ("12.99 T", "12.99")]
    items = []
    for (description, code, tag), label, (line, amount) in zip(rf.STUB_GROC["items"], GROC_LABELS, amounts):
        also = [("10 @ 4.19", 1), (line, 1)] if description == "Little Veg" else [(line, 1)]
        items.append(run.item(description, label, amount, product_code=code, tax_code=tag, also=also))
    summary = {"subtotal": run.value("59.18"), "total": run.value("61.92"), "tax_lines": tax_lines(run), "tenders": [tender(run)]}
    run.stub("grocery", "SYNTH MART", items, summary, final=3, single=True)


def test_sc157_a_a_failed_engine_reads_the_receipt_like_a_photographed_one_with_a_note(pdf_store, local_model, monkeypatch, caplog):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-GROC"]()))
    printed_groc_stub(run)  # Shaped with the real engine, then the engine is made to fail.
    fault(monkeypatch)
    caplog.set_level(logging.WARNING)
    run.extract()
    record = run.record
    noted(run, FAILED_NOTE)
    assert items_of(record) == rf.EXP_GROC["items"] and [item["product_code"] for item in record["items"]] == rf.EXP_GROC["codes"]
    assert (record["items"][1]["quantity"], record["items"][1]["unit_price_minor"]) == ("10", 419)  # Today's count_lines.
    assert (record["subtotal_minor"], record["tax_minor"], record["total_minor"]) == (5918, 274, 6192)
    found = [entry for entry in caplog.records if "item table read" in entry.getMessage()]
    assert len(found) == 1 and "RuntimeError" in found[0].getMessage()
    for forbidden in ("SYNTH", "RUFFLES", "61.92"):
        assert forbidden not in caplog.text
    no_grid(run)
    finished(run)


def test_sc157_b_a_failed_engine_on_a_headed_receipt_keeps_todays_total_check_and_adds_no_shipping(pdf_store, local_model, monkeypatch):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-ONLINE"]()))
    items = [run.item(label, label, rf.ONLINE_ROWS[number][3], quantity=rf.ONLINE_ROWS[number][1], unit_price=rf.ONLINE_ROWS[number][2])
             for number, label in enumerate(ONLINE_LABELS)]
    summary = {"subtotal": run.value("80.96", "Subtotal"), "order_discount": run.value("8.00", "Discounts", quote="-8.00"), "tax": run.value("5.10", "Tax"),
               "total": run.value("84.05", "Order Total")}
    run.stub("general", "SYNTH SHOP ONLINE", items, summary, final=3, category="electronics", single=True)
    fault(monkeypatch)
    run.extract()
    record = run.record
    noted(run, FAILED_NOTE)
    assert items_of(record) == rf.EXP_ONLINE["items"][:3] and "Shipping" not in [item["description"] for item in record["items"]]
    reasons(record, "78.06 USD", "84.05 USD")
    no_grid(run)  # The printed `Item Qty Price Total` heading makes a printed grid, and it decides nothing (OD-1).
    finished(run)


# === SC-164: version and existing records ====================================================================================

def seeded_by_the_previous_version(pdf_store, local_model, monkeypatch):
    """RC-GROC recorded with the version patched to v58 and the engine fault double, the model's own reading."""
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-GROC"]()))
    printed_groc_stub(run)
    with monkeypatch.context() as patch:
        patch.setattr(extraction, "EXTRACTION_VERSION", V58)
        fault(patch)
        run.extract()
    assert run.run["prompt_version"] == V58
    return run


def test_sc164_a_receipt_recorded_by_the_previous_version_is_read_again_by_the_engine(pdf_store, local_model, monkeypatch):
    assert extraction.EXTRACTION_VERSION != V58
    run = seeded_by_the_previous_version(pdf_store, local_model, monkeypatch)
    seeded, receipt_id = run.run["id"], run.run["publication"]["id"]
    noted(run, FAILED_NOTE)
    groc_stub(run)  # The same reading under the new version: a new run (not reused), the engine's values, and no failure note.
    run.extract()
    assert run.run["id"] != seeded and run.run["prompt_version"] == extraction.EXTRACTION_VERSION and run.run["publication"]["id"] == receipt_id
    expect_groc(run)
    assert FAILED_NOTE not in run.notes
    finished(run)


def test_sc164_b_a_receipt_you_decided_is_never_rewritten_by_the_new_version(pdf_store, local_model, monkeypatch):
    run = seeded_by_the_previous_version(pdf_store, local_model, monkeypatch)
    receipt_id = run.run["publication"]["id"]
    Ledger(run.store).review("receipt", receipt_id, "verified")

    def rows():
        with run.store.connection() as db:
            return [[tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")] for table in ("receipts", "receipt_items", "receipt_tax_lines")]
    before = rows()
    groc_stub(run)
    run.extract()
    assert run.run["prompt_version"] == extraction.EXTRACTION_VERSION
    assert rows() == before
    finished(run)


def test_sc164_step3_no_migration_file_was_added():
    from pathlib import Path
    folder = Path(extraction.__file__).resolve().parent.parent / "library" / "migrations"
    names = sorted(path.name for path in folder.iterdir() if path.suffix == ".sql")
    # The listing at START_HEAD, 001 to 084 exactly (names and order), then exactly the one file pdf-table-engine-investments adds (OD-4, FR-188, SC-184),
    # then item Paid, receipt tax evidence and tax review.
    assert (len(names[:84]), names[83]) == (84, "084_donation_screenshot.sql") and [int(name[:3]) for name in names[:84]] == list(range(1, 85))
    assert names[84:] == ["085_investment_printed_price.sql", "086_item_paid.sql", "087_receipt_tax_evidence.sql", "088_receipt_tax_review.sql"]


# === SC-165: determinism =====================================================================================================

TABLES = ("receipts", "receipt_items", "receipt_tax_lines", "record_corrections", "financial_evidence_links", "document_segments", "category_splits")


def snapshot(run):
    """The rows a run published, as SQL holds them: every column but the clock's and the private review revision, in id order, with the run's own id (a source key) replaced. An evidence link
    is deleted and written again by each publication (today's behaviour), so its own row id is left out; what it links is compared."""
    found = {}
    with run.store.connection() as db:
        for table in TABLES:
            columns = [row[1] for row in db.execute(f"PRAGMA table_info({table})")]
            if table == "receipts":
                columns.remove("tax_revision")  # Each publication invalidates review, even when the reading is identical.
            kept = ", ".join(column for column in columns if column not in ("updated_at", "created_at") and not (table == "financial_evidence_links" and column == "id"))
            found[table] = [tuple(str(value).replace(run.run["id"], "RUN") for value in row) for row in db.execute(f"SELECT {kept} FROM {table} ORDER BY 1")]
    return found


def engine_json(run):
    """The engine's whole reading of the run's evidence, serialized."""
    return json.dumps(receipt_tables.read(run.evidence).reading, default=lambda value: getattr(value, "__dict__", str(value)), sort_keys=True)


@pytest.mark.parametrize("name", ["GROC-STRAY", "ONLINE-WAS-EQ"])
def test_sc165_receipt_a_second_run_on_the_same_reading_publishes_the_same_rows_notes_and_guesses(pdf_store, local_model, name):
    run, _ = groc(pdf_store, local_model, name) if name == "GROC-STRAY" else online(pdf_store, local_model, name, wrong=False)
    first_asked, first_record, first_rows, first_engine = Counter(run.asked()), run.record, snapshot(run), engine_json(run)
    assert run.notes and (run.guesses == [] if name == "GROC-STRAY" else len(run.guesses) == 1)
    groc_stub(run, name) if name == "GROC-STRAY" else online_stub(run, wrong=False)  # The double pops its answers: the same ones again.
    run.extract_again()
    assert snapshot(run) == first_rows
    assert (run.record["details"], run.record["issues"]) == (first_record["details"], first_record["issues"])
    assert Counter(run.asked()) == first_asked
    assert engine_json(run) == first_engine


def test_sc165_worked_out_line_totals_a_second_run_publishes_the_same_rows_notes_guesses_and_evidence(pdf_store, local_model):
    run, _ = online(pdf_store, local_model, "ONLINE-QTY")
    first_asked, first_record, first_rows, first_engine = Counter(run.asked()), run.record, snapshot(run), engine_json(run)
    assert [guess["kind"] for guess in run.guesses] == ["line_total_worked_out"] * 3 and len(run.notes) >= 3
    online_stub(run)  # The double pops its answers: the same ones again.
    run.extract_again()
    assert snapshot(run) == first_rows
    assert (run.record["details"], run.record["issues"]) == (first_record["details"], first_record["issues"])
    assert [item["details"] for item in run.record["items"]] == [item["details"] for item in first_record["items"]]
    assert Counter(run.asked()) == first_asked
    assert engine_json(run) == first_engine


# === Duplicate capture =======================================================================================================

def test_duplicate_rc_groc_dropped_twice_is_one_file_and_one_receipt(pdf_store, local_model):
    inbox, store = pdf_store
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-GROC"]()))
    make_pdf(inbox / "copy.pdf", rf.FIXTURES["RC-GROC"]())
    assert store.job(inbox_scan(store))["counts"] == {"duplicate": 1, "unchanged": 1}  # The second copy has the same bytes: a duplicate link, as today.
    groc_stub(run)
    run.extract()
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM blobs").fetchone()[0] == 1 and db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1
    expect_groc(run)
    finished(run)


# === SL-04: summary charges, money off, worked-out line totals, rates, evidence ================================================

# --- SC-149: summary charges (RC-ONLINE) -------------------------------------------------------------------------------------------

def test_sc149_step2_a_summary_charge_is_an_item_the_checks_add_to_the_subtotal_and_the_shares_sum_to_the_total(pdf_store, local_model):
    run, before = online(pdf_store, local_model)
    record = run.record
    assert items_of(record) == rf.EXP_ONLINE["items"]
    shipping = record["items"][3]
    assert shipping["details"]["summary_charge"]["label"] == "Shipping" and shipping["details"]["summary_charge"]["locator"]["line_ids"]
    assert (shipping["quantity"], shipping["unit_price_minor"]) == (None, None) and shipping["category"] in (None, "")
    assert [bool((item["details"] or {}).get("summary_charge")) for item in record["items"]] == [False, False, False, True]
    assert (record["subtotal_minor"], record["discount_minor"], record["tax_minor"], record["tip_minor"], record["total_minor"]) == (8096, 800, 510, None, 8405)
    assert [(entry["tender_type"], entry["minor"], entry["last_four"]) for entry in record["details"]["tenders"]] == [("card", 8405, "4821")]
    shares = shares_of(run.store, run.run["publication"]["id"])[0]
    # Hand-worked: Shipping's taxed answer is empty, so the 5.10 tax follows every item's amount (splits.tax_parts, today's rule), like the 8.00 off: each share is
    # amount × 84.05 / 86.95, so Shipping's is 5.99 × 0.96665 = 5.79 and the others 15.45 (15.447), 24.16 (24.157), 38.65 (38.656); the two spare cents go to the largest
    # remainders (15.447 and 24.157 round up).
    shares = shares_of(run.store, run.run["publication"]["id"])[0]
    assert shares == [1545, 2416, 3865, 579] and [item["share_minor"] for item in record["items"]] == shares
    assert record["totals_mismatch"] is False
    assert record["issues"] == [] and record["review_status"] == "verified"
    assert not [item for item in record["items"] if (item["details"] or {}).get("line_total_worked_out")]  # SC-154 step 3: a printed line total column works nothing out.
    assert run.guesses == []
    no_feature_review(record)
    with run.store.connection() as db:
        assert db.execute("SELECT sum(amount_minor) FROM category_splits WHERE receipt_id=? AND transaction_id IS NULL", (run.run["publication"]["id"],)).fetchone()[0] == 8405
    finished(run, before)


def test_sc149_step3_a_receipt_printing_no_summary_charge_checks_exactly_as_today(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-SMALL"]()))
    items = [run.item("Coffee", "COFFEE", "4.50"), run.item("Muffin", "MUFFIN", "3.25")]
    run.stub("general", "SYNTH CAFE", items, {"subtotal": run.value("7.75", "SUBTOTAL"), "total": run.value("8.39", "TOTAL"), "tax": run.value("0.64", "TAX")}, final=2)
    run.extract()
    record = run.record
    assert items_of(record) == rf.EXP_SMALL["items"]
    assert (record["subtotal_minor"], record["tax_minor"], record["total_minor"]) == (rf.EXP_SMALL["subtotal"], rf.EXP_SMALL["tax"], rf.EXP_SMALL["total"])
    assert not [item for item in record["items"] if (item["details"] or {}).get("summary_charge")]
    auto(record)
    finished(run)


def test_sc149_step3_without_a_summary_charge_a_misprinted_total_has_todays_wording(pdf_store, local_model):
    pages = [rf.page_of(rf.small_items(("4.50", "3.25", "7.75", "0.64", "8.49")))]
    run = started_as(started(pdf_store, local_model, pages))
    items = [run.item("Coffee", "COFFEE", "4.50"), run.item("Muffin", "MUFFIN", "3.25")]
    run.stub("general", "SYNTH CAFE", items, {"subtotal": run.value("7.75", "SUBTOTAL"), "total": run.value("8.49", "TOTAL"), "tax": run.value("0.64", "TAX")}, final=2)
    run.extract()
    reasons(run.record, "Subtotal, tax and tip (8.39 USD) do not equal the total (8.49 USD).")
    assert not [issue for issue in run.record["issues"] if "charges" in issue]
    finished(run)


# --- shares_charge: the shares and checks count a summary charge (P7.8, hand-worked) ---------------------------------------------

CHARGE_CASES = [("CHARGE-PLAIN", "10.00", "15.00", "-", [600, 400, 500], "Item line totals (15.00 USD)"),
                ("CHARGE-DISCOUNT", "10.00", "12.00", "-3.00", [480, 320, 400], "Item line totals (15.00 USD)"),
                ("CHARGE-INSIDE", "7.00", "12.00", "-3.00", [480, 320, 400], "Item line totals (12.00 USD)")]


@pytest.mark.parametrize("name, subtotal, total, discount, expected, broken", CHARGE_CASES, ids=[case[0] for case in CHARGE_CASES])
def test_shares_charge_a_summary_charge_takes_its_own_share_and_never_moves_an_order_discount_onto_the_goods(pdf_store, local_model, name, subtotal, total, discount,
                                                                                                           expected, broken):
    run = started_as(started(pdf_store, local_model, rf.RECORD_FIXTURES[name]()))
    summary = {"subtotal": run.value(subtotal, "Subtotal"), "total": run.value(total, "Total"), "tax": run.value("0.00", "Tax")}
    if discount != "-":
        summary["order_discount"] = run.value("3.00", "Discounts", quote="-3.00")
    run.stub("general", "SYNTH SHOP", [run.item("Widget", "WIDGET", "6.00"), run.item("Gadget", "GADGET", "4.00")], summary, final=3, category="household",
             categories=["household", "electronics", "shipping"])  # Three categories, so the shares are each item's own and not one category's total.
    run.extract()
    receipt_id = run.run["publication"]["id"]

    def holds(record):
        assert [item["share_minor"] for item in record["items"]] == expected and shares_of(run.store, receipt_id)[0] == expected
        assert items_of(record)[2][0] == "Shipping" and (record["items"][2]["details"] or {}).get("summary_charge")
        assert record["totals_mismatch"] is False
    record = run.record
    holds(record)
    auto(record)  # No review reason and no item-sum warning (hand-worked: the goods alone make the subtotal, less a discount the subtotal already has off).
    ledger = Ledger(run.store)
    ledger.correct_item(receipt_id, 1, "11.00")  # An edit that works the item-sum warning out again (refresh_item_sum).
    edited = run.record
    assert [issue for issue in edited["issues"] if broken in issue], edited["issues"]  # The goods alone, never with Shipping, are compared with the subtotal.
    assert edited["totals_mismatch"] is False
    ledger.correct_item(receipt_id, 1, "6.00")
    again = run.record
    assert [issue for issue in again["issues"] if "Item line totals" in issue] == []
    assert [item["share_minor"] for item in again["items"]] == expected and again["totals_mismatch"] is False
    finished(run)


def test_shares_charge_the_base_of_the_shares_holds_the_charge_when_the_goods_alone_carry_the_tax():
    """Hand-worked, on the ledger's own division: widget 6.00 and gadget 4.00 taxed, Shipping 5.00 not (so the tax 1.00 is theirs alone), subtotal 10.00, total 16.00. The base
    is the subtotal plus the charge, 15.00, which the three lines make: no order discount to spread, so each keeps its amount and the goods take the tax in proportion
    (0.60 and 0.40): 6.60, 4.40 and 5.00. Leaving the charge out of the base would take 5.00 off the three lines and give 6.78, 4.52 and 4.70."""
    receipt = {"subtotal_minor": 1000, "discount_minor": None, "tax_minor": 100, "tip_minor": None, "total_minor": 1600, "printed_total_minor": None, "currency": "USD",
               "category": "household", "charges": 500, "tax_lines": [], "tax_source": None, "one_category": 0, "receipt_kind": "general", "document_kind": "receipt"}
    items = [{"description": name, "line_total_minor": minor, "discount_minor": None, "taxed": taxed, "tax_code": None, "category": category}
             for name, minor, taxed, category in (("Widget", 600, True, "household"), ("Gadget", 400, True, "electronics"), ("Shipping", 500, False, "shipping"))]
    assert Ledger.net_subtotal(receipt, 500) == 1500 and Ledger.net_subtotal(receipt) == 1000
    assert [share[2] for share in Ledger.shares(receipt, items, 1600, "USD", None)] == [660, 440, 500]


# --- SC-150: side lines, priced side lines, delivery fee, dining rule (RC-DINE) ------------------------------------------------

def dine(pdf_store, local_model, total="27.38"):
    """RC-DINE (or the same receipt with its total misprinted), recorded with STUB-DINE: the amounts the print holds cited where they are printed."""
    pages = [rf.page_of([(x, y, total if text == "27.38" else text) for x, y, text in rf.dine_items()])]
    run = started_as(started(pdf_store, local_model, pages))
    items = [run.item("Burger", "Burger", "14.50"), run.item("Fries", "Fries", "4.25"), run.item("+ Cheese", "+ Cheese", "1.00"), run.item("No onions", "No onions", "0.00")]
    summary = {"subtotal": run.value("19.75", "Subtotal"), "tax": run.value("1.63", "Tax"), "tip": run.value("4.00", "Tip"), "total": run.value(total, "Total")}
    run.stub("dining", "SYNTH BURGER BAR", items, summary, final=4, category="dining")
    run.extract()
    return run


def test_sc150_a_delivery_fee_is_an_item_the_dining_check_adds_and_a_side_line_is_not_an_item(pdf_store, local_model):
    run = dine(pdf_store, local_model)
    record = run.record
    assert items_of(record) == rf.EXP_DINE["items"]
    assert [bool((item["details"] or {}).get("summary_charge")) for item in record["items"]] == [False, False, False, True]
    assert (record["subtotal_minor"], record["tax_minor"], record["tip_minor"], record["total_minor"]) == (1975, 163, 400, 2738)
    texts = {line.id: line.text for line in run.lines}
    assert [texts[line_id].split()[0] for line_id in record["items"][0]["line_ids"]] == ["Burger", "No"]  # Burger cites its row's line, then the side line under it.
    noted(run, "No onions")
    assert {split["category"] for split in record["splits"]} == {"dining"}
    dining = next(check for check in record["checks"] if check["name"] == "dining")
    assert dining["passes"] is True and dining["figure"]["minor"] == 2738
    auto(record)
    finished(run)


def test_sc150_the_dining_check_with_a_delivery_fee_fails_with_the_wording_naming_charges(pdf_store, local_model):
    run = dine(pdf_store, local_model, total="27.48")  # 19.75 + 2.00 + 1.63 + 4.00 = 27.38, not 27.48.
    record = run.record
    assert items_of(record) == rf.EXP_DINE["items"] and record["total_minor"] == 2748
    reasons(record, "Subtotal, charges, tax, tip and gratuity (27.38 USD) do not equal the total (27.48 USD).")
    assert len(record["issues"]) == 1
    no_feature_review(record)
    finished(run)


# --- SC-151: money off ---------------------------------------------------------------------------------------------------------

def coupon_run(pdf_store, local_model, name, coupon_as_item=True):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES[name]()))
    items = [run.item("Milk", "MILK", "3.49"), run.item("Bread", "BREAD", "2.50")]
    if coupon_as_item:
        items.insert(1, run.item("Coupon", "COUPON", "0.50"))
    else:
        items[0] = run.item("Milk", "MILK", "3.49", discount="0.50")
    summary = {"subtotal": run.printed("5.49", 1), "tax": run.printed("0.00"), "total": run.printed("5.49", 2)}
    run.stub("grocery", "SYNTH GROCER", items, summary, final=len(items), category="groceries")
    run.extract()
    return run


@pytest.mark.parametrize("name", ["RC-COUPON", "COUPON-PAREN", "COUPON-LEAD", "COUPON-CR", "COUPON-WORD"])
def test_sc151_a_row_printed_as_money_off_is_recorded_negative_with_a_note_whatever_the_model_answered(pdf_store, local_model, name):
    run = coupon_run(pdf_store, local_model, name)
    record = run.record
    assert items_of(record) == [("Milk", 349), ("Coupon", -50), ("Bread", 250)]
    noted(run, "Coupon", "money off")
    assert (record["subtotal_minor"], record["tax_minor"], record["total_minor"]) == (549, 0, 549)
    auto(record)  # 349 - 50 + 250 = 549 (the item-sum check holds) and 549 + 0 = 549.
    finished(run)


def test_sc151_step2_a_coupon_the_model_gave_as_the_items_discount_takes_its_amount_from_the_print(pdf_store, local_model):
    run = coupon_run(pdf_store, local_model, "RC-COUPON", coupon_as_item=False)
    record = run.record
    assert items_of(record, "discount_minor") == [("Milk", 349, 50), ("Bread", 250, None)]
    assert [note for note in run.notes if "COUPON" in note or "Coupon" in note or "wasn't classified" in note] == []
    assert run.guesses == []
    texts = {line.id: line.text for line in run.lines}
    cited = [texts[line_id] for line_id in record["items"][0]["line_ids"]]  # The coupon row's lines are cited with the item (the reader may print a label and its amount as two lines).
    assert any(text.startswith("MILK") for text in cited) and any(text.startswith("COUPON") for text in cited) and any("0.50" in text for text in cited)
    auto(record)  # The item-sum check is skipped (an item has its own discount: today's rule); the total check holds.
    finished(run)


def test_sc151_step4_a_returned_item_keeps_todays_rule_and_gets_no_money_off_note(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.RECORD_FIXTURES["SMALL-RETURN"]()))
    items = [run.item("Coffee", "COFFEE", "4.50"), run.item("Muffin", "RETURN MUFFIN", "3.25", returned=True)]
    run.stub("general", "SYNTH CAFE", items, {"subtotal": run.value("1.25", "SUBTOTAL"), "tax": run.value("0.00", "TAX"), "total": run.value("1.25", "TOTAL")}, final=2)
    run.extract()
    record = run.record
    assert items_of(record) == [("Coffee", 450), ("Muffin", -325)]
    assert [note for note in run.notes if "money off" in note] == []
    auto(record)
    finished(run)


def test_cr1_2_a_model_discount_equal_to_an_items_printed_price_is_cleared_and_the_shares_follow_the_printed_amounts(pdf_store, local_model):
    """FR-158: on an engine-read row the model's discount decides nothing; `4.50` is Coffee's printed price, never money off, so no discount is stored and the shares
    are hand-worked from 450 and 325 (450 / 775 x 839 = 487.2, 325 / 775 x 839 = 351.8: 487 + 352 = 839)."""
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-SMALL"]()))
    items = [run.item("Coffee", "COFFEE", "4.50", discount="4.50"), run.item("Muffin", "MUFFIN", "3.25")]
    run.stub("general", "SYNTH CAFE", items, {"subtotal": run.value("7.75", "SUBTOTAL"), "total": run.value("8.39", "TOTAL"), "tax": run.value("0.64", "TAX")}, final=2)
    run.extract()
    record = run.record
    assert items_of(record, "discount_minor") == [("Coffee", 450, None), ("Muffin", 325, None)]
    assert [item["share_minor"] for item in record["items"]] == [487, 352] == shares_of(run.store, run.run["publication"]["id"])[0]
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM receipt_items WHERE receipt_id=? AND discount_minor IS NOT NULL", (run.run["publication"]["id"],)).fetchone()[0] == 0
    auto(record)
    finished(run)


# --- SC-153 (a): the total check names the charges ---------------------------------------------------------------------------------

def test_sc153_a_a_misprinted_total_fails_the_check_that_names_the_charges_and_every_item_is_kept(pdf_store, local_model):
    run, before = online(pdf_store, local_model, "ONLINE-BADTOTAL", wrong=False, total="85.05")
    record = run.record
    assert items_of(record) == rf.EXP_ONLINE["items"] and record["total_minor"] == 8505
    reasons(record, "Subtotal, charges, tax and tip less discounts (84.05 USD) do not equal the total (85.05 USD).")
    assert len(record["issues"]) == 1
    no_feature_review(record)
    finished(run, before)


# --- SC-154: line totals worked out --------------------------------------------------------------------------------------------

WORKED = ["Line 1: no line total is printed; worked out as 2 × 7.99 = 15.98, which with the other lines makes the subtotal 80.96.",
          "Line 2: no line total is printed; worked out as 1 × 24.99 = 24.99, which with the other lines makes the subtotal 80.96.",
          "Line 3: no line total is printed; worked out as 1 × 39.99 = 39.99, which with the other lines makes the subtotal 80.96."]


def test_sc154_a_a_table_with_quantity_and_unit_price_and_no_line_total_works_every_row_out(pdf_store, local_model):
    run, before = online(pdf_store, local_model, "ONLINE-QTY")
    record = run.record
    assert items_of(record, "quantity", "unit_price_minor") == [("USB-C Cable 2m", 1598, "2", 799), ("Wireless Mouse", 2499, "1", 2499), ("Desk Lamp", 3999, "1", 3999),
                                                                ("Shipping", 599, None, None)]
    goods = record["items"][:3]
    assert [item["details"]["line_total_worked_out"]["quantity"] for item in goods] == ["2", "1", "1"]
    assert [item["details"]["line_total_worked_out"]["unit_price"] for item in goods] == ["7.99", "24.99", "39.99"]
    assert all(item["details"]["line_total_worked_out"]["locator"]["line_ids"] for item in goods)
    assert "line_total_worked_out" not in (record["items"][3]["details"] or {})
    for text in WORKED:
        assert text in run.notes
        assert text not in record["issues"]
    assert [guess["kind"] for guess in run.guesses] == ["line_total_worked_out"] * 3
    assert [guess["text"] for guess in run.guesses] == WORKED
    # The trace of a worked row: quantity times unit price is the line total (receipt.worked_line).
    names = [check["name"] for check in record["checks"]]
    assert [name for name in names if name.startswith("worked_line")] == ["worked_line:1", "worked_line:2", "worked_line:3"]
    trace = document_traces.TRACES["receipt.worked_line"](run.store, "receipt.worked_line", {"receipt_id": str(run.run["publication"]["id"]), "position": "1"})
    assert trace["reconciles"] is True
    auto(record)
    finished(run, before)


def test_sc154_b_a_table_whose_products_do_not_make_the_subtotal_works_nothing_out(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["ONLINE-QTY-BAD"]()))
    items = [run.item(label, label, "1.00") for label in ONLINE_LABELS]
    summary = {"subtotal": run.value("81.96", "Subtotal"), "total": run.value("85.05", "Order Total"), "tax": run.value("5.10", "Tax"),
               "order_discount": run.value("8.00", "Discounts", quote="-8.00")}
    run.stub("general", "SYNTH SHOP ONLINE", items, summary, final=4, category="electronics")
    run.extract()
    record = run.record
    assert items_of(record, "quantity") == [("USB-C Cable 2m", 799, "2"), ("Wireless Mouse", 2499, "1"), ("Desk Lamp", 3999, "1"), ("Shipping", 599, None)]
    assert not [item for item in record["items"] if (item["details"] or {}).get("line_total_worked_out")]
    assert [note for note in run.notes if "worked out" in note] == [] and run.guesses == []
    reasons(record, "Item line totals (72.97 USD) do not equal the subtotal (81.96 USD).")
    assert len(record["issues"]) == 1  # The total check holds: 81.96 - 8.00 + 5.99 + 5.10 = 85.05.
    finished(run)


# --- SC-155 step 3: a unit price with more decimals than cents -----------------------------------------------------------------

def test_sc155_step3_a_receipt_unit_price_printed_with_three_decimals_keeps_its_text_and_checks_on_it(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.RECORD_FIXTURES["RC-SMALL-RATE"]()))
    items = [run.item("Coffee", "COFFEE", "4.50"), run.item("Muffin", "MUFFIN", "6.00", quantity="3", unit_price="2.00")]
    run.stub("general", "SYNTH CAFE", items, {"subtotal": run.value("11.42", "SUBTOTAL"), "total": run.value("12.06", "TOTAL"), "tax": run.value("0.64", "TAX")}, final=2)
    run.extract()
    record = run.record
    assert items_of(record, "quantity", "unit_price_minor") == [("Coffee", 450, None, None), ("Muffin", 692, "2", 346)]
    assert record["items"][1]["details"]["unit_price"]["text"] == "3.459" and record["items"][1]["details"]["unit_price"]["locator"]["quotes"]
    assert "unit_price" not in (record["items"][0]["details"] or {})
    assert record["items"][1]["display"]["unit_price_minor"] == "3.459"
    assert record["items"][1]["table"]["unit_price"]["display"] == "3.459 USD"
    assert [issue for issue in record["issues"] if "precision" in issue] == []
    auto(record)  # The product check on the printed price: 2 x 3.459 = 6.918 = 6.92.
    finished(run)


# --- SC-158: evidence lights the printed words --------------------------------------------------------------------------------

def test_sc158_step1_an_items_amount_cites_its_word_and_its_lines_are_every_line_of_its_row(pdf_store, local_model):
    run = dine(pdf_store, local_model)
    burger = run.record["items"][0]
    texts = {line.id: line.text for line in run.lines}
    assert burger["cell_evidence"]["amount"]["quote"] == "14.50"
    assert [texts[line_id] for line_id in burger["line_ids"]] == ["Burger 14.50", "No onions"]  # Both lines of the row, in order.
    delivery = run.record["items"][3]
    assert delivery["cell_evidence"]["amount"]["quote"] == "2.00"  # A summary charge cites its amount word.


def test_sc158_steps2_to_4_tax_lines_the_total_and_a_count_cite_their_own_words(pdf_store, local_model):
    run, _ = groc(pdf_store, local_model)
    receipt_id = run.run["publication"]["id"]
    texts = {line.id: line.text for line in run.lines}
    with run.store.connection() as db:
        locators = [json.loads(found[0]) for found in db.execute("SELECT locator_json FROM receipt_tax_lines WHERE receipt_id=? ORDER BY position", (receipt_id,))]
        total = provenance_for(db, "receipt", receipt_id, "total")["provenance"]["document"]
    assert [texts[locator["line_ids"][0]].split()[0] for locator in locators] == ["T", "B"]  # The tax line's own printed line, then the line of its amount.
    assert [locator["cells"]["amount"]["quote"] for locator in locators] == ["1.01", "1.73"]  # Not the `$12.99` and `$46.19` the lines print.
    assert [cell["quote"] for cell in total["cells"]] == ["61.92"]
    amounts = [line.id for line in run.lines if line.text.strip().endswith("61.92")]  # The total's amount, then the tender's: the reader prints them top to bottom.
    assert len(amounts) == 2 and total["lines"] == [amounts[0]]  # Not the tender line.
    little = run.record["items"][1]
    assert [texts[line_id].split()[0] for line_id in little["line_ids"] if texts[line_id].split()[0] in ("211180042", "10")] == ["211180042", "10"]  # Its row line, then its count line.
    assert (little["cell_evidence"]["quantity"]["quote"], little["cell_evidence"]["unit_price"]["quote"]) == ("10", "4.19")
    assert little["cell_evidence"]["amount"]["quote"] == "41.90"


# === SL-05: several receipts in one file (RC-PAIR) ============================================================================

SPLIT_REASON = "This receipt was split from a file holding several; confirm the split on the document's page."


def page_start(run, page):
    """The id of the first evidence line of a page."""
    return next(line.id for line in run.lines if extraction.line_page(line.id) == page)


def part_of(run, first, last=None):
    """The ids of the evidence lines from the line `first` (an id) up to the line before `last`, or to the end of its page."""
    ids = [line.id for line in run.lines]
    start = ids.index(first)
    stop = ids.index(last) if last else next((number for number in range(start, len(ids)) if extraction.line_page(ids[number]) != extraction.line_page(first)), len(ids))
    return set(ids[start:stop])


def scoped(run, build, scope):
    """The model double `build()` makes for one receipt of the file, whose questions and citations lie in the lines `scope`, taken out of `run`."""
    run.scope = scope
    try:
        build()
    finally:
        run.scope = None
    answers, run.local_model["by_schema"] = run.local_model["by_schema"], {}
    return answers


def small_stub(run, printed=False):
    """RC-SMALL's model double, classes right and no item amount (the engine's cells decide), or the model's own printed reading (the engine failed)."""
    items = [run.item("Coffee", "COFFEE", "4.50" if printed else None), run.item("Muffin", "MUFFIN", "3.25" if printed else None)]
    run.stub("general", "SYNTH CAFE", items, {"subtotal": run.value("7.75", "SUBTOTAL"), "total": run.value("8.39", "TOTAL"), "tax": run.value("0.64", "TAX")}, final=2,
             single=printed)


def pair_stub(run, printed=False, fail_summary=False):
    """The model double for RC-PAIR: the file's classification, `ReceiptStarts` giving page 2's first line, each part's classification, and each part's own answers
    in file order (the double pops them by schema)."""
    first = scoped(run, (lambda: printed_groc_stub(run)) if printed else (lambda: groc_stub(run, wrong=False)), part_of(run, page_start(run, 1)))
    second = scoped(run, lambda: small_stub(run, printed), part_of(run, page_start(run, 2)))
    replies = {}
    for answers in (first, second):
        for name, entries in answers.items():
            replies.setdefault(name, []).extend(entries)
    replies["Classification"].insert(0, first["Classification"][0])  # The file's own classification comes first.
    start = next(line for line in run.lines if line.id == page_start(run, 2))
    replies["ReceiptStarts"] = [{"starts": [{"line_id": start.id, "quote": start.text}]}]
    if fail_summary:
        replies["ReceiptSummary"][0] = {"unexpected": "not a summary"}  # A model error on part 2: the run fails as runs fail today.
    run.local_model["by_schema"] = replies
    run.before = len(run.local_model["requests"])


def pair(pdf_store, local_model, extract=True, **options):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-PAIR"]()))
    before = run.fingerprint()
    pair_stub(run, **options)
    if extract:
        run.extract()
    return run, before


def parts(run):
    """The two receipts of the run, as `Ledger.record` returns them, in file order."""
    ledger = Ledger(run.store)
    return [ledger.record("receipt", part["id"]) for part in run.run["publication"]["segments"]]


def notes_in(record):
    return (record["details"] or {}).get("notes", [])


def whole_file_covered(run):
    """C-segments: the parts the document lists cover its lines, each line in exactly one, in order."""
    lines = [line.id for line in run.lines if line.text.strip()]
    spans = [(lines.index(row["first_line_id"]), lines.index(row["last_line_id"])) for row in run.extraction.split(run.doc["id"])["segments"]]
    assert spans[0][0] == 0 and spans[-1][1] == len(lines) - 1 and all(spans[number][1] + 1 == spans[number + 1][0] for number in range(len(spans) - 1))
    return spans


def expect_pair(run, confirmed=False):
    """SC-159 step 1's end state (and, once the split is confirmed, step 2's): two receipts, each read from its own rows and anchors."""
    assert len(run.run["publication"]["segments"]) == 2 and len(whole_file_covered(run)) == 2
    groc, small = parts(run)
    assert items_of(groc) == rf.EXP_GROC["items"] and items_of(small) == rf.EXP_SMALL["items"]
    assert (groc["subtotal_minor"], groc["tax_minor"], groc["total_minor"]) == (5918, 274, 6192)
    assert (small["subtotal_minor"], small["tax_minor"], small["total_minor"]) == (rf.EXP_SMALL["subtotal"], rf.EXP_SMALL["tax"], rf.EXP_SMALL["total"])
    assert [item["product_code"] for item in groc["items"]] == rf.EXP_GROC["codes"] and [item["product_code"] for item in small["items"]] == [None, None]
    assert [(line["code"], line["amount_minor"]) for line in groc["tax_lines"]] == rf.EXP_GROC["tax_lines"] and small["tax_lines"] == []  # The anchors of the other page are not here.
    assert [entry["minor"] for entry in groc["details"]["tenders"]] == [6192] and not (small["details"] or {}).get("tenders")
    assert [issue for record in (groc, small) for issue in record["issues"]] == ([] if confirmed else [SPLIT_REASON] * 2)
    for record in (groc, small):
        assert record["review_status"] == ("verified" if confirmed else "needs_review")
        assert [note for note in notes_in(record) if "wasn't placed in any column" in note] == []
    return groc, small


def stable(rows):
    """A snapshot less its `category_splits` row ids: the table is derived and rewritten receipt by receipt (`DELETE` and `INSERT`), so the second receipt's rows get new
    rowids, which no scenario reads (SC-165 lists the other tables)."""
    return {table: [row[1:] for row in found] if table == "category_splits" else found for table, found in rows.items()}


def pair_requests_are_per_part(run):
    """Each part's questions carry its own lines and tables only (receipt 1 has no anchor of page 1, and the reverse)."""
    for schemas, mine, other in ((("ReceiptGrocerySummary", "GroceryItems"), "SYNTH MART", "SYNTH CAFE"), (("ReceiptSummary", "Items"), "SYNTH CAFE", "SYNTH MART")):
        asked = [json.dumps(request) for schema in schemas for request in run.requests(schema)]
        assert any(mine in text for text in asked) and not any(other in text for text in asked), schemas
    assert not any("COFFEE" in json.dumps(request) for request in run.requests("GroceryItems")) and not any("RUFFLES" in json.dumps(request) for request in run.requests("Items"))
    no_grid(run)


def only_the_split_reason(record):
    """The split's reason and today's layout reviews (a PDF read like a photographed one keeps them) and no other issue."""
    assert SPLIT_REASON in record["issues"] and [issue for issue in record["issues"] if issue != SPLIT_REASON and "PDF layout needs review" not in issue] == []


def test_sc159_a_file_of_two_receipts_is_read_by_the_engine_part_by_part_and_the_split_is_confirmed_and_changed(pdf_store, local_model):
    run, before = pair(pdf_store, local_model)
    # Step 1: two receipts, each with the split reason and no other.
    first = expect_pair(run)
    pair_requests_are_per_part(run)
    assert run.run["publication"]["split_confirmed"] is False
    assert Counter(run.asked())["ReceiptStarts"] == 1 and Counter(run.asked())["Classification"] == 3
    assert [item["category"] for record in first for item in record["items"]] == ["groceries"] * 5
    ids = [part["id"] for part in run.run["publication"]["segments"]]
    # Step 2: Confirm split drops the reason from both: both count automatically.
    assert run.extraction.confirm_split(run.doc["id"])["confirmed"] is True
    expect_pair(run, confirmed=True)
    # Step 3: Extract again gives the same two ids, items and amounts, and the split is still confirmed.
    pair_stub(run)
    run.extract(force=True)
    assert [part["id"] for part in run.run["publication"]["segments"]] == ids
    expect_pair(run, confirmed=True)
    assert run.run["publication"]["split_confirmed"] is True
    again = stable(snapshot(run))  # FR-173: a third reading of the unchanged file changes nothing (the confirm left each item's own status as it was, so the first
    pair_stub(run)  # re-extraction is compared with the next, not with the state before it).
    run.extract(force=True)
    assert stable(snapshot(run)) == again
    # Step 4: a split you change, with a start at the Water Filter row: three parts, every line in exactly one.
    water = next(line for line in run.lines if line.text.startswith("07200120 WATER FILTER"))
    page_two = next(line for line in run.lines if extraction.line_page(line.id) == 2)
    run.extraction.set_split(run.doc["id"], ["page-1-layout-line-1", water.id, page_two.id])
    ahead, behind = part_of(run, "page-1-layout-line-1", water.id), part_of(run, water.id)
    cut = {
        "Classification": [], "ReceiptIdentity": [], "PurchaseDescription": [], "Rewards": [], "ReceiptGrocerySummary": [], "GroceryItems": [], "ReceiptSummary": [], "Items": []}
    answers = [
        scoped(run, lambda: run.stub("grocery", "SYNTH MART", [run.item("Ruffles", "071057174 RUFFLES", product_code="071057174"), run.item("Little Veg", "211180042 LITLE VEGET",
                                                                                                                                  product_code="211180042")], {}, final=2), ahead),
        scoped(run, lambda: run.stub("grocery", "WATER FILTER", [run.item("Water Filter", "07200120 WATER FILTER", product_code="07200120")], {}, final=1,
                                     classify="07200120 WATER FILTER"), behind),
        scoped(run, lambda: small_stub(run), part_of(run, page_two.id))]
    for part in answers:
        for name, entries in part.items():
            cut[name].extend(entries)
    cut["Classification"].insert(0, answers[0]["Classification"][0])
    run.local_model["by_schema"] = cut
    run.before = len(run.local_model["requests"])
    run.extract(force=True)
    assert len(run.run["publication"]["segments"]) == 3 and len(whole_file_covered(run)) == 3
    cut_parts = parts(run)
    assert {"Ruffles", "Little Veg"} <= {item["description"] for item in cut_parts[0]["items"]} and "Water Filter" in {item["description"] for item in cut_parts[1]["items"]}
    assert items_of(cut_parts[2]) == rf.EXP_SMALL["items"]  # Page 2 is read as before: a cut inside page 1 doesn't touch it.
    assert run.fingerprint() == before and run.extraction.split(run.doc["id"])["confirmed"] is True  # The user's split counts as confirmed.
    finished(run)


def test_cr1_4_two_receipts_printed_one_above_the_other_on_one_page_each_get_their_own_rows_and_totals(pdf_store, local_model):
    """FR-167, CR1-4: a split inside a page. The first total closes the first receipt only: the second part is read on its own lines, with its own rows, anchors and checks."""
    run = started_as(started(pdf_store, local_model, rf.RECORD_FIXTURES["RC-STACK"]()))
    bakery = next(line for line in run.lines if line.text.startswith("SYNTH BAKERY"))
    top, bottom = part_of(run, run.lines[0].id, bakery.id), part_of(run, bakery.id)

    def cafe():
        run.stub("general", "SYNTH CAFE", [run.item("Coffee", "COFFEE"), run.item("Muffin", "MUFFIN")],
                 {"subtotal": run.value("7.75", "SUBTOTAL"), "total": run.value("8.39", "TOTAL"), "tax": run.value("0.64", "TAX")}, final=2)

    def shop():
        run.stub("general", "SYNTH BAKERY", [run.item("Bagel", "BAGEL"), run.item("Tea", "TEA")],
                 {"subtotal": run.value("5.00", "SUBTOTAL"), "total": run.value("5.40", "TOTAL"), "tax": run.value("0.40", "TAX")}, final=2)
    first, second = scoped(run, cafe, top), scoped(run, shop, bottom)
    replies = {}
    for answers in (first, second):
        for name, entries in answers.items():
            replies.setdefault(name, []).extend(entries)
    replies["Classification"].insert(0, first["Classification"][0])
    replies["ReceiptStarts"] = [{"starts": [{"line_id": bakery.id, "quote": bakery.text}]}]
    run.local_model["by_schema"] = replies
    run.before = len(run.local_model["requests"])
    run.extract()
    assert len(run.run["publication"]["segments"]) == 2
    cafe_record, bakery_record = parts(run)
    assert items_of(cafe_record) == [("Coffee", 450), ("Muffin", 325)] and items_of(bakery_record) == [("Bagel", 300), ("Tea", 200)]
    assert [(record["subtotal_minor"], record["tax_minor"], record["total_minor"]) for record in (cafe_record, bakery_record)] == [(775, 64, 839), (500, 40, 540)]
    assert [item["share_minor"] for item in bakery_record["items"]] == [324, 216]  # 300 / 500 x 540 and 200 / 500 x 540, hand-worked.
    for record in (cafe_record, bakery_record):
        assert [issue for issue in record["issues"] if issue != SPLIT_REASON] == []
        assert [note for note in notes_in(record) if "no item table" in note or "wasn't placed" in note or "isn't in the printed item columns" in note] == []
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 2
        assert [row[0] for row in db.execute("SELECT count(*) FROM receipt_items GROUP BY receipt_id ORDER BY receipt_id")] == [2, 2]
    finished(run)


# --- SC-157 (c): the engine fails on a file of two receipts ---------------------------------------------------------------------

def test_sc157_c_a_failed_engine_reads_every_receipt_of_the_file_like_a_photographed_one_and_the_split_stands(pdf_store, local_model, monkeypatch, caplog):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-PAIR"]()))
    pair_stub(run, printed=True)  # Shaped with the real engine, then the engine is made to fail.
    fault(monkeypatch)
    caplog.set_level(logging.WARNING)
    run.extract()
    assert len(run.run["publication"]["segments"]) == 2 and len(whole_file_covered(run)) == 2  # C-segments(2): the split is unchanged.
    groc, small = parts(run)
    for record in (groc, small):
        assert FAILED_NOTE in notes_in(record) and record["review_status"] == "needs_review"
        only_the_split_reason(record)
    assert items_of(groc) == rf.EXP_GROC["items"] and items_of(small) == rf.EXP_SMALL["items"]
    assert (groc["total_minor"], small["total_minor"]) == (6192, 839)
    found = [entry for entry in caplog.records if "item table read" in entry.getMessage()]
    assert len(found) == 1 and "RuntimeError" in found[0].getMessage()  # One failure for the file, not one per part.
    for forbidden in ("SYNTH", "RUFFLES", "COFFEE", "61.92"):
        assert forbidden not in caplog.text
    no_grid(run)
    finished(run)


def test_sc157_c_a_part_with_no_text_page_gets_no_failure_note_and_is_read_as_before(pdf_store, local_model, monkeypatch):
    """FR-165 reads the printed columns of a part with a text page; a part with none (a scan) has none to fail, so it takes no note (the decision for SL-03's open issue)."""
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-PAIR"]()))
    original = extraction.read_result

    def scanned_second_page(value):
        result = original(value)
        result.pages[1].layout = None  # Page 2 has no layout to read: a reading of it can only be a photographed one.
        return result
    monkeypatch.setattr(extraction, "read_result", scanned_second_page)
    run.evidence = scanned_second_page(run.service.get(run.parse_id)["result"])
    run.lines = list(extraction.evidence_lines(run.evidence))
    pair_stub(run, printed=True)
    fault(monkeypatch)
    run.extract()
    groc, small = parts(run)
    assert notes_in(groc).count(FAILED_NOTE) == 1 and FAILED_NOTE not in notes_in(small) and notes_in(small) == []
    assert items_of(groc) == rf.EXP_GROC["items"] and items_of(small) == rf.EXP_SMALL["items"]
    only_the_split_reason(small)
    finished(run)


# --- The retry and concurrent-Extract variants for RC-PAIR ----------------------------------------------------------------------

def test_pair_retry_a_failed_run_publishes_nothing_and_extract_again_gives_the_end_state_of_a_clean_run(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-PAIR"]()))
    before = run.fingerprint()
    pair_stub(run, fail_summary=True)
    config = ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning")
    run_id, _ = run.extraction.enqueue(run.doc["id"], run.parse_id, config)
    run.extraction.run(run_id, Work.detached())
    assert run.extraction.get(run_id)["status"] == "failed"
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 0 and db.execute("SELECT count(*) FROM document_segments").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM receipt_items").fetchone()[0] == 0
    pair_stub(run)
    run.extract()
    expect_pair(run)
    with run.store.connection() as db:  # No duplicate segment or receipt.
        assert db.execute("SELECT count(*) FROM document_segments").fetchone()[0] == 2 and db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 2
    finished(run, before)


def test_pair_concurrent_two_extract_requests_in_a_row_are_one_run_and_two_receipts(pdf_store, local_model):
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-PAIR"]()))
    pair_stub(run)
    config = ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning")
    first, _ = run.extraction.enqueue(run.doc["id"], run.parse_id, config)
    second, _ = run.extraction.enqueue(run.doc["id"], run.parse_id, config)
    assert first == second  # The queue's dedupe: one run for both requests.
    run.extraction.run(first, Work.detached())
    run.run = run.extraction.get(first)
    assert run.run["status"] == "succeeded", run.run["error"]
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM extraction_runs WHERE document_id=?", (run.doc["id"],)).fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 2
    expect_pair(run)
    finished(run)
