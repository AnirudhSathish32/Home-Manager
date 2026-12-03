"""A scanned receipt read one printed cell per line (docs/documents.md "Tax codes on receipts" and "Repeated item lines"): an item amount copied with its
tax-code mark (`1.25T`) is the amount, its mark the item's tax code; an identical item row printed twice that the reading listed once is listed again.
Synthetic receipt only (a Dollar-Tree-style slip, every item 1.25 and taxed T), read through the real vision path and extraction service with stubbed answers."""

import re

import pytest

from document_forms_fixtures import MISSING, replies
from home_manager.app.manager import Manager
from home_manager.documents import extraction
from home_manager.documents.extraction import HEADER_MODELS, Item, repeated_rows, unmarked_item, without_mark
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.documents.receipt_schema import TextLine
from home_manager.finance.ledger import HouseholdConfig
from home_manager.library.scanner import ScanLimits
from model_server import vision_answer
from test_extraction import extract
from test_receipts import make_receipt

ITEMS = ["MATCHES MINI BOX 32/10PK", "STEAK KNIFE SET 4PK", "POWER CLIPS W/GRIP 3PK", "POWER CLIPS W/GRIP 3PK"]
# The receipt as the vision reading splits it: each item's label, quantity, price and marked total on lines of their own.
PRINTED = [("SYNTH DOLLAR STORE", 0), ("Store# 2021", 0), ("1455 Peachtree Parkway", 0), ("10/20/2026", 0), ("DESCRIPTION", 0), ("QTY", 1), ("PRICE", 2),
           ("TOTAL", 0)]
for label in ITEMS:
    PRINTED += [(label, 0), ("1", 1), ("1.25", 2), ("1.25T", 0)]
PRINTED += [("Sub Total", 0), ("$5.00", 1), ("SALES TAX", 0), ("$0.35", 1), ("Total", 0), ("$5.35", 1), ("AMERICAN EXPRESS", 0), ("$5.35", 1)]
TEXTS = [text for text, _ in PRINTED]


def line(number):
    """Evidence quoting line `number` (1-based) whole."""
    return {"line_id": f"line-{number}", "quote": TEXTS[number - 1]}


def label_line(index):
    """The line number of item `index`'s label (0-based item)."""
    return 9 + 4 * index


def row(index, total="1.25T", start=None, **fields):
    """The reading's row for item `index`, citing its label, price and total lines (from the block at `start`'s label line when given)."""
    first = start or label_line(index)
    return {"description": ITEMS[index], "product_code": None, "quantity": "1", "unit_price": "1.25", "line_total": total, "discount": None, "taxed": None,
            "tax_code": None, "returned": None, "evidence": [line(first), line(first + 2), line(first + 3)], **fields}


def money(text, number):
    return {"value": text, "status": "proposed", "evidence": [line(number)]}


def dollar_replies(items):
    merchant = {"value": "SYNTH DOLLAR STORE", "status": "proposed", "evidence": [line(1)]}
    date = {"value": "2026-10-20", "status": "proposed", "evidence": [line(4)]}
    summary = {"merchant": merchant, "purchase_date": date, "currency": MISSING, "subtotal": money("5.00", 26), "tax": money("0.35", 28), "tip": MISSING,
               "total": money("5.35", 30)}
    return replies(Classification={"document_type": "receipt", "evidence": [line(1)], "issuer": merchant, "document_date": date},
                   ReceiptSummary=summary, ReceiptIdentity={"seller": merchant, "seller_basis": "printed", "location": MISSING},
                   Items={"items": items}, PurchaseDescription={"description": None, "category": "household supplies", "recurrence": None,
                                                                "item_categories": ["household supplies"] * 4},
                   Rewards={"rewards": []})


@pytest.fixture
def recorded(tmp_path, local_model):
    """record(items): the slip transcribed by the vision double and recorded with the reading's `items`; returns (manager, the run)."""
    managers = []

    def record(items):
        manager = Manager(tmp_path / "control", ScanLimits(stability_seconds=0))
        managers.append(manager)
        manager.configure(str(tmp_path / "managed"))
        make_receipt(manager.store.library.inbox / "dollar.png")
        local_model["output"] = vision_answer(TEXTS, indents=[indent for _, indent in PRINTED])
        manager.configure_vision(local_model["config"])
        manager.start_inbox()
        manager.future.result(timeout=30)
        manager.configure_reasoning(ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning"))
        manager.configure_household(HouseholdConfig(auto_identify_items=False))
        doc = manager.store.documents()["items"][0]
        parse_id = manager.receipts.history(doc["id"])[0]["id"]
        local_model["by_schema"] = dollar_replies(items)
        return manager, extract(manager, doc, parse_id)

    yield record
    for manager in managers:
        manager.close()


def items_of(store, receipt_id):
    with store.connection() as db:
        return [tuple(found) for found in db.execute("SELECT description,line_total_minor,tax_code FROM receipt_items WHERE receipt_id=? ORDER BY position",
                                                     (receipt_id,))]


def splits_of(store, receipt_id):
    """(each item's share in position order, the receipt's own split rows that carry no item)."""
    with store.connection() as db:
        found = db.execute("SELECT i.position,s.amount_minor FROM category_splits s LEFT JOIN receipt_items i ON i.id=s.receipt_item_id "
                           "WHERE s.receipt_id=? AND s.transaction_id IS NULL ORDER BY i.position", (receipt_id,)).fetchall()
    return [amount for position, amount in found if position is not None], [amount for position, amount in found if position is None]


def test_a_marked_total_and_a_row_listed_once_record_every_printed_item(recorded):
    """The reported slip: the reading copies `1.25T` and lists the second POWER CLIPS once. Every line keeps its 1.25 and T, the fourth is added, and the
    whole total is shared among the items (no "Not matched to an item")."""
    manager, run = recorded([row(0), row(1), row(2)])
    assert run["status"] == "succeeded", run["error"]
    receipt_id = run["publication"]["id"]
    assert items_of(manager.store, receipt_id) == [(label, 125, "T") for label in ITEMS]
    shares, unmatched = splits_of(manager.store, receipt_id)
    assert sum(shares) == 535 and len(shares) == 4 and unmatched == []
    record = manager.ledger.record("receipt", receipt_id)
    assert record.get("unmatched_minor") in (None, 0)
    assert not any("line total" in issue for issue in record["issues"])
    assert any("is printed again with the same amount" in note for note in record["issues"] + (record.get("notes") or []))


def test_a_reading_that_lists_every_row_is_kept_as_it_is(recorded):
    manager, run = recorded([row(0), row(1), row(2), row(3)])
    assert run["status"] == "succeeded", run["error"]
    record = manager.ledger.record("receipt", run["publication"]["id"])
    assert items_of(manager.store, run["publication"]["id"]) == [(label, 125, "T") for label in ITEMS]
    assert not any("printed again" in note for note in record["issues"] + (record.get("notes") or []))


# --- The two helpers on their own ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [("1.25T", ("1.25", "T")), ("4.29 BF", ("4.29", "BF")), ("$1.25 T", ("$1.25", "T")), ("(2.00)N", ("(2.00)", "N")),
                                            ("1.25", ("1.25", None)), ("25.00 USD", ("25.00 USD", None)), ("12.00CR", ("12.00CR", None)),
                                            ("3.49 EA", ("3.49 EA", None)), ("ABC", ("ABC", None)), (None, (None, None))])
def test_without_mark(text, expected):
    assert without_mark(text) == expected


def item(**fields):
    return Item.model_validate({**row(0), **fields})


def test_unmarked_item_keeps_a_given_code_and_takes_the_mark_otherwise():
    assert (unmarked_item(item()).line_total, unmarked_item(item()).tax_code) == ("1.25", "T")
    assert unmarked_item(item(tax_code="X")).tax_code == "X"
    assert unmarked_item(item(line_total="1.25")) == item(line_total="1.25")


LINES = [TextLine(id=f"line-{number}", text=text, block_ids=[], indent=indent) for number, (text, indent) in enumerate(PRINTED, 1)]


def header():
    return HEADER_MODELS["receipt"].model_validate(dollar_replies([])["ReceiptSummary"][0])


def cited(rows):
    return [[cite.line_id for cite in found.evidence] for found in rows]


def test_repeated_rows_adds_only_an_uncited_identical_block_above_the_summary():
    rows = [Item.model_validate(row(index)) for index in range(3)]
    found, notes = repeated_rows(rows, LINES, header())
    assert [found_row.description for found_row in found] == ITEMS
    assert cited(found)[3] == ["line-21", "line-23", "line-24"] and len(notes) == 1
    # Every row listed: nothing changes.
    every = [Item.model_validate(row(index)) for index in range(4)]
    assert repeated_rows(every, LINES, header()) == (every, [])


def test_two_rows_citing_one_block_take_the_two_printed_blocks():
    rows = [Item.model_validate(row(index)) for index in range(3)] + [Item.model_validate(row(2))]
    found, notes = repeated_rows(rows, LINES, header())
    assert cited(found)[2:] == [["line-17", "line-19", "line-20"], ["line-21", "line-23", "line-24"]] and len(found) == 4 and notes == []


def test_a_different_amount_or_a_block_below_the_total_is_not_a_repeat():
    changed = [found.model_copy(update={"text": "1.50T"}) if found.id == "line-24" else found for found in LINES]
    rows = [Item.model_validate(row(index)) for index in range(3)]
    assert repeated_rows(rows, changed, header()) == (rows, [])
    # The same block printed again below the total (a reprinted slip) is never an item of this receipt.
    below = [*LINES[:20], *LINES[24:], *[found.model_copy(update={"id": f"line-{len(LINES) + number}"})
                                         for number, found in enumerate(LINES[16:20], 1)]]
    assert repeated_rows(rows, below, header()) == (rows, [])


# --- Code review round 1: what is never taken for a repeated item ----------------------------------------------------------------------------------

def slip(*texts, total_at=None):
    """Lines of a small slip (indent 0) and a header whose total cites line `total_at` (1-based; None: no summary amount cited)."""
    found = [TextLine(id=f"line-{number}", text=text, block_ids=[], indent=0) for number, text in enumerate(texts, 1)]
    # No merchant or date citation: every line but the total's stays free for a copy (code review round 3).
    summary = dict(dollar_replies([])["ReceiptSummary"][0], merchant=MISSING, purchase_date=MISSING, subtotal=MISSING, tax=MISSING)
    summary["total"] = ({"value": texts[total_at - 1].split()[-1], "status": "proposed", "evidence": [{"line_id": f"line-{total_at}", "quote": texts[total_at - 1]}]}
                        if total_at else MISSING)
    return found, HEADER_MODELS["receipt"].model_validate(summary)


def slip_row(found, description, total, *numbers, **fields):
    return Item.model_validate({"description": description, "product_code": None, "quantity": None, "unit_price": None, "line_total": total, "discount": None,
                                "taxed": None, "tax_code": None, "returned": None,
                                "evidence": [{"line_id": f"line-{number}", "quote": found[number - 1].text} for number in numbers], **fields})


def test_a_price_line_or_an_unpriced_side_line_is_never_copied_as_an_item():
    found, header = slip("CLIPS", "1.25", "1.25", "Total 1.25", total_at=4)
    price_only = [slip_row(found, "CLIPS", "1.25", 3)]  # The row cites only its total: its block is a bare price, which the unit price line repeats.
    assert repeated_rows(price_only, found, header) == (price_only, [])
    found, header = slip("BURGER 12.00", "No Allergies", "FRIES 4.00", "No Allergies", "Total 16.00", total_at=5)
    side = [slip_row(found, "BURGER", "12.00", 1), slip_row(found, "No Allergies", "0.00", 2), slip_row(found, "FRIES", "4.00", 3)]
    assert repeated_rows(side, found, header) == (side, [])


def test_with_no_summary_amount_cited_nothing_is_added():
    """A customer copy printed below the total: with no cited total there is no boundary, so its item is never added."""
    found, header = slip("ITEM 1.25T", "Total 1.25", "CUSTOMER COPY", "ITEM 1.25T", "Total 1.25")
    rows = [slip_row(found, "ITEM", "1.25T", 1)]
    assert repeated_rows(rows, found, header) == (rows, [])


def test_a_copy_quotes_its_own_line_and_keeps_its_tax_code():
    found, header = slip("CLIPS  1.25T", "CLIPS 1.25T", "Total 2.50", total_at=3)
    rows, notes = repeated_rows([slip_row(found, "CLIPS", "1.25T", 1)], found, header)
    assert [[(cite.line_id, cite.quote) for cite in row.evidence] for row in rows] == [[("line-1", "CLIPS  1.25T")], [("line-2", "CLIPS 1.25T")]]
    assert len(notes) == 1
    line_text = {line.id: line.text for line in found}
    assert [extraction.code_printed("T", row.evidence, line_text) for row in rows] == [True, True]


def test_a_moved_row_comes_back_in_printed_order():
    found, header = slip("APPLE 1.00", "BREAD 2.00", "APPLE 1.00", "Total 4.00", total_at=4)
    rows = [slip_row(found, "APPLE", "1.00", 1), slip_row(found, "APPLE", "1.00", 1), slip_row(found, "BREAD", "2.00", 2)]
    moved, notes = repeated_rows(rows, found, header)
    assert [(row.description, [cite.line_id for cite in row.evidence]) for row in moved] == [("APPLE", ["line-1"]), ("BREAD", ["line-2"]), ("APPLE", ["line-3"])]
    assert notes == []  # A moved citation changes no item or amount.


def test_a_marked_price_line_never_names_an_item():
    """Code review round 2: `T-SHIRT` cites only `1.25 T`; the omitted SOAP's `1.25 T` is not a second T-SHIRT."""
    found, header = slip("T-SHIRT", "1.25 T", "SOAP", "1.25 T", "Total 2.50", total_at=5)
    rows = [slip_row(found, "T-SHIRT", "1.25", 2)]
    assert repeated_rows(rows, found, header) == (rows, [])


@pytest.mark.parametrize("price", ["1.25 ea", "1.25 EA.", "1.25 each", "1.25/lb"])
def test_a_price_line_with_a_unit_never_names_an_item(price):
    """Code review round 3: `APPLE EA` citing only `1.25 ea` is not copied onto the omitted SOAP's identical price line."""
    found, header = slip("APPLE", price, "SOAP", price, "Total 2.50", total_at=5)
    rows = [slip_row(found, "APPLE EA", "1.25", 2)]
    assert repeated_rows(rows, found, header) == (rows, [])


def test_the_small_slip_leaves_a_named_repeat_free_to_copy():
    """The guard above is what stops those copies: the same slip with the item named on its own line is copied."""
    found, header = slip("SOAP 1.25 ea", "SOAP 1.25 ea", "Total 2.50", total_at=3)
    rows, notes = repeated_rows([slip_row(found, "SOAP", "1.25", 1)], found, header)
    assert [[cite.line_id for cite in row.evidence] for row in rows] == [["line-1"], ["line-2"]] and len(notes) == 1


@pytest.mark.parametrize("text, words", [
    ("1.25 T", []), ("1.25T", []), ("4.29 BF", []), ("3.49 EA", []), ("12.00CR", []), ("$5.35", []), ("1.25 ea", []), ("1.25 EA.", []), ("1.25 each", []),
    ("1.25/lb", []), ("(2.00) N", []), ("POWER CLIPS W/GRIP 3PK", ["POWER", "CLIPS", "W", "GRIP", "3PK"]), ("RUFFLES BF 4.29", ["RUFFLES", "BF"]),
    ("TEA 2.00", ["TEA"]), ("T-SHIRT 1.25 T", ["T", "SHIRT"]), ("BANANAS 2 LB 1.36", ["BANANAS", "2"]), ("2 @ 1.50", ["2"])])
def test_label_words_are_the_words_before_the_last_amount(text, words):
    assert extraction.label_words(text) == words


@pytest.mark.parametrize("description, text, named", [
    ("Tea", "TEA 2.00", True), ("BOX", "BOX 1.00", True), ("GV Milk", "GV MILK 3.49", True), ("Milk", "MILKGAL 3.49", True),
    ("POWER CLIPS W/GRIP 3PK", "POWER CLIPS W/GRIP 3PK", True), ("Ruffles", "071057174 RUFFLES BF 4.29", True),
    ("T-SHIRT", "1.25 T", False), ("T-SHIRT", "T 1.25", False), ("APPLE EA", "1.25 ea", False), ("APPLE EA", "EA 1.25", False),
    ("Great Value Milk", "GV MLK 3.49", True),  # Words the model wrote out: GV is their initials, MLK shortens MILK.
    ("BF", "RUFFLES BF 4.29", True), ("Soap", "1.25 SOAP", False)])
def test_names_item(description, text, named):
    assert extraction.names_item(description, text) is named


@pytest.mark.parametrize("label", ["TEA 2.00", "BOX 2.00", "GV MILK 2.00", "MILKGAL 2.00"])
def test_a_repeat_named_by_short_or_run_together_words_is_copied(label):
    """Short names (TEA, BOX), abbreviations (GV MILK) and words run together (MILKGAL) name their item, so their repeat is recovered."""
    description = {"TEA 2.00": "Tea", "BOX 2.00": "Box", "GV MILK 2.00": "GV Milk", "MILKGAL 2.00": "Milk"}[label]
    found, header = slip(label, label, "Total 4.00", total_at=3)
    rows, notes = repeated_rows([slip_row(found, description, "2.00", 1)], found, header)
    assert [[cite.line_id for cite in row.evidence] for row in rows] == [["line-1"], ["line-2"]] and len(notes) == 1


# --- Code review round 4: a mark before its price, other currencies and whole-number prices, summary and reference lines -----------------------------

@pytest.mark.parametrize("price, others, code", [
    ("BF 4.29", (), "BF"),                                    # The row's own code.
    ("BF 4.29", ("VEG BF 1.36", "MILK BF 2.00"), None),      # A code printed before the price on two item lines.
    ("€1.25 each", (), None), ("¥601 each", (), None), ("601 each", (), None), ("601 BF", (), "BF")])
def test_a_price_line_never_names_an_item_whatever_its_mark_currency_or_unit(price, others, code):
    """`RUFFLES BF` (or `APPLE EACH`) citing only its price line is not copied onto the omitted SOAP's identical price line."""
    found, header = slip("RUFFLES", price, "SOAP", price, *others, "Total 8.58", total_at=5 + len(others))
    amount = re.search(r"\d[\d,]*(?:\.\d+)?", price).group(0)
    rows = [slip_row(found, "RUFFLES BF" if "BF" in price else "APPLE EACH", amount, 2, tax_code=code)]
    assert repeated_rows(rows, found, header) == (rows, [])


def test_a_reference_price_or_a_summary_line_never_names_an_item():
    found, header = slip("COLA", "Regular Price 1.25", "CHIPS", "Regular Price 1.25", "Total 2.50", total_at=5)
    rows = [slip_row(found, "Regular Cola", "1.25", 2)]
    assert repeated_rows(rows, found, header) == (rows, [])
    # A Subtotal the model listed as an item, with the subtotal missing from the summary: the later total is the only boundary.
    found, header = slip("CLIPS 1.25", "SUBTOTAL 1.25", "SOAP 1.25", "SUBTOTAL 1.25", "Total 2.50", total_at=5)
    rows = [slip_row(found, "Clips", "1.25", 1), slip_row(found, "Subtotal", "1.25", 2), slip_row(found, "Soap", "1.25", 3)]
    assert repeated_rows(rows, found, header) == (rows, [])


@pytest.mark.parametrize("description, text, named", [
    ("Total Greens", "TOTAL GREENS 3.00", True),  # A summary phrase is the whole label; a product starting with it is still a product.
    ("Mini Box", "MINI BOX 1.00", True), ("Subtotal", "Sub Total $5.00", False), ("Visa", "VISA ****4821 5.35", False),
    ("Sales tax", "SALES TAX 0.35", False), ("Regular Cola", "Regular Price 1.25", False)])
def test_names_item_reads_summary_and_reference_lines_as_the_item_engine_does(description, text, named):
    assert extraction.names_item(description, text) is named


def test_receipt_marks():
    found, _ = slip("POWER CLIPS W/GRIP 3PK", "1.25T", "MINI BOX 1.00", "RUFFLES BF 4.29", "VEG BF 1.36", "Total 5.00")
    assert extraction.receipt_marks(found) == {"T"}  # Not PK (a pack count), nor BF or BOX: a word before a price may end a name (code review round 5).


# --- Code review round 5: no mark is inferred from words before a price, the name must be mostly on the line, the engine reads the summary lines ---------

def test_short_names_that_also_end_other_labels_are_still_recovered():
    found, header = slip("TEA 2.00", "TEA 2.00", "BLACK TEA 3.00", "GREEN TEA 4.00", "Total 11.00", total_at=5)
    rows = [slip_row(found, "Tea", "2.00", 1), slip_row(found, "Black Tea", "3.00", 3), slip_row(found, "Green Tea", "4.00", 4)]
    copied, notes = repeated_rows(rows, found, header)
    assert [[cite.line_id for cite in row.evidence] for row in copied] == [["line-1"], ["line-2"], ["line-3"], ["line-4"]] and len(notes) == 1


@pytest.mark.parametrize("price", ["BF €4.29", "BF ¥601", "BF 4.29"])
def test_a_mark_before_a_price_in_any_currency_never_names_an_item(price):
    found, header = slip("RUFFLES", price, "SOAP", price, "VEG BF €1.36", "MILK BF €2.00", "Total 8.58", total_at=7)
    amount = price.split()[-1].lstrip("€¥")
    rows = [slip_row(found, "RUFFLES BF", amount, 2)]
    assert repeated_rows(rows, found, header) == (rows, [])


@pytest.mark.parametrize("line, description", [("GST 5% 0.35", "GST"), ("T = GA TAX 7.75000 on $12.99 1.01", "GA Tax")])
def test_a_tax_line_the_engine_reads_as_tax_never_names_an_item(line, description):
    found, header = slip("CLIPS 12.99", line, "SOAP 12.99", line, "Total 30.00", total_at=5)
    rows = [slip_row(found, "Clips", "12.99", 1), slip_row(found, description, line.split()[-1], 2), slip_row(found, "Soap", "12.99", 3)]
    assert repeated_rows(rows, found, header) == (rows, [])


def test_a_fee_printed_twice_above_the_subtotal_is_two_items():
    """A fee or money off is a summary anchor only below the subtotal (FR-154); above it, it is a line like any other."""
    found, header = slip("BAG FEE 0.10", "BAG FEE 0.10", "Subtotal 0.20", "Total 0.20", total_at=4)
    header = header.model_copy(update={"subtotal": header.total.model_copy(update={"value": "0.20", "evidence": [
        extraction.EvidenceQuote(line_id="line-3", quote="Subtotal 0.20")]})})
    copied, notes = repeated_rows([slip_row(found, "Bag fee", "0.10", 1)], found, header)
    assert [[cite.line_id for cite in row.evidence] for row in copied] == [["line-1"], ["line-2"]] and len(notes) == 1


@pytest.mark.parametrize("description, text, named", [
    ("RUFFLES BF", "BF 4.29", False), ("Ruffles Chips", "071057174 RUFFLES BF 4.29", True), ("Ruffles", "RUFFLES BF 4.29", True),
    ("GST", "GST 5% 0.35", False), ("Bag fee", "BAG FEE 0.10", True), ("Great Value Whole Milk", "GV WHL MILK 3.49", True)])
def test_names_item_wants_most_of_the_name_on_the_line(description, text, named):
    assert extraction.names_item(description, text) is named


# --- Code review round 6: the label is what is printed before the last amount, and the items end at a printed summary line too ---------------------------

def test_a_tax_line_with_its_rate_inside_never_names_an_item():
    found, header = slip("CLIPS 1.00", "SALES 7.75% TAX 0.35", "SOAP 1.00", "SALES 7.75% TAX 0.35", "Total 2.70", total_at=5)
    rows = [slip_row(found, "Clips", "1.00", 1), slip_row(found, "Sales Tax", "0.35", 2), slip_row(found, "Soap", "1.00", 3)]
    assert repeated_rows(rows, found, header) == (rows, [])


def test_a_fee_below_an_uncited_printed_subtotal_is_not_copied():
    found, header = slip("SOAP 1.00", "Subtotal 1.00", "BAG FEE 0.10", "BAG FEE 0.10", "Total 1.20", total_at=5)
    rows = [slip_row(found, "Soap", "1.00", 1), slip_row(found, "Bag fee", "0.10", 3)]
    assert repeated_rows(rows, found, header) == (rows, [])


def test_a_split_subtotal_ends_the_items_but_a_total_heading_does_not():
    """A scan's `Sub Total` / `$5.00` pair is a summary line; a TOTAL column heading over the items isn't (the reported slip's lines)."""
    rows = [Item.model_validate(row(index)) for index in range(3)]
    summary = dict(dollar_replies([])["ReceiptSummary"][0], subtotal=MISSING)  # Only the tax (line 28) and total (line 30) are cited.
    found, _ = repeated_rows(rows, LINES, HEADER_MODELS["receipt"].model_validate(summary))
    assert len(found) == 4  # The TOTAL heading (line 8) didn't end the items.
    # A fifth POWER CLIPS block printed below the uncited Sub Total (lines 25 - 28), above the cited tax: never copied.
    below = [line.model_copy(update={"id": f"line-{number}"}) for number, line in enumerate([*LINES[:26], *LINES[16:20], *LINES[26:]], 1)]
    summary = dict(summary, **{name: {"value": value, "status": "proposed", "evidence": [{"line_id": f"line-{number}", "quote": below[number - 1].text}]}
                               for name, value, number in (("tax", "0.35", 32), ("total", "5.35", 34))})
    found, _ = repeated_rows(rows, below, HEADER_MODELS["receipt"].model_validate(summary))
    assert [[cite.line_id for cite in found_row.evidence][0] for found_row in found] == ["line-9", "line-13", "line-17", "line-21"]


@pytest.mark.parametrize("label, description", [("3 MUSKETEERS 2.00", "3 Musketeers"), ("7 UP 2.00", "7 Up"), ("1.5L WATER 2.00", "Water")])
def test_a_name_opening_with_a_number_is_recovered(label, description):
    found, header = slip(label, label, "Total 4.00", total_at=3)
    copied, notes = repeated_rows([slip_row(found, description, "2.00", 1)], found, header)
    assert [[cite.line_id for cite in row.evidence] for row in copied] == [["line-1"], ["line-2"]] and len(notes) == 1


# --- Descriptions in words the receipt doesn't print ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("description, text, named", [
    ("Great Value Whole Milk", "GV WHL MLK 3.49", True), ("Boneless Chicken Breast", "BNLS CHKN BRST 8.99", True), ("Great Value Eggs", "GV EGGS 2.99", True),
    ("Dairy", "GV WHL MILK 3.49", False),         # Words the line doesn't print, abbreviated or not: no tie to the item, so no copy.
    ("Coffee", "TEA 2.00", False),                # Short words only, and none of the description's: nothing ties the line to the item.
    ("Beef", "BF 4.29", False), ("Beef Franks", "BF 4.29", False),  # A lone two-letter word may be a tax mark: never an abbreviation or initials.
    ("RUFFLES BF", "BF 4.29", False), ("Subtotal", "SUBTOTAL 1.25", False), ("Regular Cola", "Regular Price 1.25", False), ("APPLE EACH", "1.25 each", False)])
def test_names_item_reads_abbreviations_and_printed_names(description, text, named):
    assert extraction.names_item(description, text) is named


@pytest.mark.parametrize("label, description", [("GV WHL MLK 3.49", "Great Value Whole Milk"), ("BNLS CHKN 8.99", "Boneless Chicken"), ("GV WHL MILK 3.49", "GV Milk")])
def test_a_repeat_the_model_described_in_its_own_words_is_recovered(label, description):
    amount = label.split()[-1]
    found, header = slip(label, label, f"Total {amount}", total_at=3)
    copied, notes = repeated_rows([slip_row(found, description, amount, 1)], found, header)
    assert [[cite.line_id for cite in row.evidence] for row in copied] == [["line-1"], ["line-2"]] and len(notes) == 1
    assert [row.description for row in copied] == [description, description]


# --- Code review (abbreviations) round 1: a price-detail or department line, and initials on an unknown mark, never name an item -------------------------

@pytest.mark.parametrize("detail", ["QTY 1 PRICE 1.25", "UNIT PRICE 1.25", "GROCERY 1.25"])
def test_a_price_detail_or_department_line_never_names_an_item(detail):
    found, header = slip("APPLE 1.25", detail, "SOAP 1.25", detail, "Total 2.50", total_at=5)
    rows = [slip_row(found, "Apple", "1.25", 2), slip_row(found, "Soap", "1.25", 3)]
    assert repeated_rows(rows, found, header) == (rows, [])


@pytest.mark.parametrize("price", ["BF NT 4.29", "BEF 4.29"])
def test_initials_or_a_shortened_word_alone_never_name_an_item(price):
    """`BF NT` may be two marks the receipt doesn't declare, `BEF` one: a lone shortened word or initials are no name."""
    found, header = slip("BEEF FRANKS 4.29", price, "SOAP 4.29", price, "Total 8.58", total_at=5)
    rows = [slip_row(found, "Beef Franks", "4.29", 2), slip_row(found, "Soap", "4.29", 3)]
    assert repeated_rows(rows, found, header) == (rows, [])


@pytest.mark.parametrize("description, text, named", [("Beef Franks", "BF NT 4.29", False), ("Beef", "BEF 4.29", False), ("Milk", "MLK 3.49", False),
                                                      ("Whole Milk", "WHL MLK 3.49", True), ("Great Value Milk", "GV MLK 3.49", True),
                                                      ("Great Value Eggs", "GV EGGS 2.99", True), ("Apple", "QTY 1 PRICE 1.25", False)])
def test_a_shortened_word_or_initials_need_a_second_word(description, text, named):
    assert extraction.names_item(description, text) is named


# --- Code review (abbreviations) round 2: a size or pack count is no name ---------------------------------------------------------------------------------

@pytest.mark.parametrize("description, text, named", [("Milk 1000ML", "1000ML 3.49", False), ("Tea 12OZ", "12OZ 3.49", False), ("Clips 3PK", "3PK 1.25", False),
                                                      ("Milk 1000ML", "MILK 1000ML 3.49", True), ("3 Musketeers", "3 MUSKETEERS 2.00", True),
                                                      ("7 Up", "7 UP 2.00", True), ("POWER CLIPS W/GRIP 3PK", "POWER CLIPS W/GRIP 3PK", True),
                                                      ("7UP", "7UP 2.00", True), ("Water 1.5L", "1.5L 2.00", False), ("Eggs 12CT", "12CT 2.99", False)])
def test_a_size_or_pack_count_never_names_an_item(description, text, named):
    assert extraction.names_item(description, text) is named


def test_a_size_line_is_not_copied_as_the_item():
    found, header = slip("MILK 1000ML", "1000ML 3.49", "SOAP", "1000ML 3.49", "Total 6.98", total_at=5)
    rows = [slip_row(found, "Milk 1000ML", "3.49", 2)]
    assert repeated_rows(rows, found, header) == (rows, [])


def test_a_name_joining_digits_to_letters_is_recovered():
    """Code review (abbreviations) round 3: 7UP is a name, not a size."""
    found, header = slip("7UP 2.00", "7UP 2.00", "Total 4.00", total_at=3)
    copied, notes = repeated_rows([slip_row(found, "7UP", "2.00", 1)], found, header)
    assert [[cite.line_id for cite in row.evidence] for row in copied] == [["line-1"], ["line-2"]] and len(notes) == 1
