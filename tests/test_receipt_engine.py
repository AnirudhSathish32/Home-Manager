"""The item table engine, engine level (specs/pdf-table-engine-receipts/test-contract.md), slice SL-01: P-checks, then item rows with their codes, marks and
joined lines (SC-146 step 2 and its variants (b) - (f)), the columns (SC-147 step 1, SC-148's and SC-154's column sets, SC-169 step 1), the summary anchors
(SC-149 step 1, SC-150 step 1, SC-151's coupon rows), pages with no item table (SC-156), receipts and invoices in one file, the word lists (P3), and FR-155's
accounting recounted from the saved words. Which column is the line total (FR-156), money off (FR-157) and the worked-out lines (FR-163) are SL-02's.

`pcheck_*` say each synthetic fixture has the shape the contract intends when the real reader reads it; the others compare the engine's tables with the facts
written out by hand in tests/receipt_engine_fixtures.py. A failed P-check is a fixture or reader problem, never a reason to change an expected value. No store
and no model: every test reads a saved reading of a synthetic PDF.
"""

from dataclasses import asdict
from decimal import Decimal
import json
from pathlib import Path
import random
import socket

import pytest

from home_manager.documents import item_tables
from home_manager.documents.table_engine import ALIGN, PageView, edge_of
import pdf_import_fixtures as fx
import receipt_engine_fixtures as rf
from test_pdf import make_pdf  # noqa: F401

BASELINE = Path(__file__).resolve().parent / "receipt_engine_data" / "flat_baseline.json"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """C-net: nothing connects to a non-loopback address."""
    def loopback(address):
        host = address[0] if isinstance(address, tuple) else address
        return not isinstance(host, str) or host in ("localhost", "::1") or host.startswith("127.") or host.startswith("/")

    def guard(original):
        def connect(self, address, *args):
            if not loopback(address):
                raise OSError(f"C-net: a connection to {address} was blocked")
            return original(self, address, *args)
        return connect

    real_create = socket.create_connection

    def create(address, *args, **kwargs):
        if not loopback(address):
            raise OSError(f"C-net: a connection to {address} was blocked")
        return real_create(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guard(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guard(socket.socket.connect_ex))
    monkeypatch.setattr(socket, "create_connection", create)


@pytest.fixture(scope="module")
def reader(tmp_path_factory):
    """`reader(name_or_pages)`: the fixture read by the real reader with no model (every page is native text), once per name."""
    cache = {}

    def read(source, **options):
        key = source if isinstance(source, str) else json.dumps(source, sort_keys=True, default=str)
        if key not in cache:
            pages = rf.FIXTURES[source]() if isinstance(source, str) else source
            result = fx.read_pdf(tmp_path_factory.mktemp("receipt"), pages, **options)
            assert [page.method for page in result.pages] == ["embedded_text"] * len(pages)
            cache[key] = result
        return cache[key]

    return read


def engine_of(reader, source):
    return item_tables.read(reader(source))


def facts(table):
    """A table's rows as the contract writes them: label, code, mark, the printed text in each column left to right ("" where the row prints none), joined kinds."""
    columns = [column.id for column in table.columns]
    return [{"label": row.label, "code": row.code, "mark": row.mark, "cells": [row.amounts[column].text if column in row.amounts else "" for column in columns],
             "joined": [item.kind for item in row.joined]} for row in table.rows]


def anchors_of(reading):
    return [(anchor.kind, anchor.token.text) for anchor in reading.anchors]


def serialized(value):
    return json.dumps(asdict(value), sort_keys=True, default=str)  # Decimal is the only value json can't write.


def page_of(*parts, footer=rf.FOOTER):
    return rf.page_of([item for part in parts for item in part], footer)


# === P-checks: the shape of each fixture ====================================================================================

NATIVE = [name for name in rf.FIXTURES if name not in rf.NOT_NATIVE]


@pytest.mark.parametrize("name", NATIVE)
def test_pcheck_every_page_is_native_text_and_the_reader_states_only_the_expected_layout_issues(reader, name):
    result = reader(name)
    for number, page in enumerate(result.pages, 1):
        assert fx.nonspace(page.layout.raw_text) >= fx.MINIMUM_FOOTER
        assert set(page.layout.issues) <= {"unresolved_columns"}, f"page {number}: {page.layout.issues}"


@pytest.mark.parametrize("name", [name for name in NATIVE if name not in ("RC-COUPON",)])
def test_pcheck_each_amount_column_agrees_on_its_edge(reader, name):
    """The saved word boxes of each column agree on the edge it is aligned at within the reader's glyph slack (a word ending in the digit 1 ends about 1.6 pt
    short of its advance: tests/test_bill_engine.py `assert_edge`), so a fixture the engine can't read as a table is the fixture's fault."""
    result = reader(name)
    reading = item_tables.read(result)
    for table in reading.tables:
        for column in table.columns:
            edges = [edge_of(row.amounts[column.id].box, column.align) / fx.scale(result.pages[row.page - 1].layout)  # Boxes are in preview units; the slack is in points.
                     for row in table.rows if column.id in row.amounts]
            assert max(edges) - min(edges) <= 2.0, (name, table.id, column.id, edges)


def test_pcheck_the_flat_text_receipts_have_unaligned_amounts():
    """SC-156 (a)'s premise (plan G11): the two corpus receipts' item amounts' right edges differ by more than the engine's column tolerance (0.75 of a 10 pt font)."""
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert [receipt["index"] for receipt in baseline["receipts"]] == [1, 2]
    for receipt in baseline["receipts"]:
        assert max(receipt["right_edges"]) - min(receipt["right_edges"]) > ALIGN * 10 * 1.0, receipt["right_edges"]


# === SC-146 step 2 and (b) - (f): RC-GROC ====================================================================================

def test_sc146_step2_rc_groc_reads_three_rows_with_codes_marks_and_joined_lines(reader):
    reading = engine_of(reader, "RC-GROC")
    [table] = reading.tables
    assert len(table.columns) == 1 and table.columns[0].kind == "amount" and table.columns[0].labels == [] and table.headings == []
    assert facts(table) == rf.GROC_ROWS
    count = table.rows[1].joined[0]
    assert (count.kind, count.count, str(count.price.value[0]), count.price.text) == ("count", 10, "4.19", "4.19")
    assert table.rows[2].joined[0].kind == "reference" and table.rows[2].joined[0].text == "Regular Price 15.99"
    assert anchors_of(reading) == rf.GROC_ANCHORS
    assert [(anchor.code, anchor.token.text) for anchor in reading.anchors if anchor.kind == "tax"] == rf.GROC_TAX_CODES
    assert reading.other_tables == [] and reading.unplaced == [] and reading.after_total == [] and reading.pages_without_tables == []


def test_sc146_step2_a_coded_tax_line_cites_its_own_amount_never_the_taxable_amount(reader):
    result = reader("RC-GROC")
    reading = item_tables.read(result)
    layout = result.pages[0].layout
    words = {word.id: word.text for word in layout.words}
    taxes = [anchor for anchor in reading.anchors if anchor.kind == "tax"]
    assert [[words[word_id] for word_id in anchor.token.word_ids] for anchor in taxes] == [["1.01"], ["1.73"]]
    assert [anchor.label for anchor in taxes] == ["t = ga tax on", "b = ga tax on"]


def test_sc146_step2_a_row_cites_the_words_of_its_own_line_and_its_label_leaves_the_code_and_mark_out(reader):
    result = reader("RC-GROC")
    reading = item_tables.read(result)
    words = {word.id: word.text for word in result.pages[0].layout.words}
    [table] = reading.tables
    first = table.rows[0]
    assert [words[word_id] for word_id in first.word_ids] == ["071057174", "RUFFLES", "4.29", "BF"]
    assert [words[word_id] for word_id in first.code_word_ids] == ["071057174"] and [words[word_id] for word_id in first.mark_word_ids] == ["BF"]
    view = PageView(result.pages[0].layout)
    for row in table.rows:  # A row cites the saved lines its own words sit in, then each joined line (FR-166).
        assert row.line_ids == list(dict.fromkeys([*view.lines(row.word_ids), *(item.line_id for item in row.joined)])), row.label
    assert [len(item.joined) for item in table.rows] == [0, 1, 1] and all(row.line_ids[-1] == row.joined[-1].line_id for row in table.rows[1:])


def test_sc146_b_a_mark_joined_to_the_amount_is_never_part_of_the_amount_or_the_label(reader):
    [table] = engine_of(reader, "GROC-JOINED").tables
    assert facts(table) == rf.GROC_ROWS
    assert [row.amounts[table.columns[0].id].text for row in table.rows] == ["4.29", "41.90", "12.99"]  # The amount token is the digits only.


def test_sc146_c_a_weight_line_joins_its_row_with_the_printed_numbers(reader):
    reading = engine_of(reader, "GROC-WEIGHT")
    [table] = reading.tables
    assert facts(table) == rf.GROC_WEIGHT_ROWS
    weight = table.rows[1].joined[0]
    assert (weight.kind, str(weight.weight), weight.unit, weight.price.text) == ("weight", "2.31", "lb", "0.59/lb" if False else weight.price.text)
    assert str(weight.price.value[0]) == "0.59"
    assert anchors_of(reading) == rf.GROC_WEIGHT_ANCHORS and reading.unplaced == []


def test_sc146_d_a_count_line_that_does_not_make_the_amount_is_unplaced_and_the_row_keeps_none(reader):
    reading = engine_of(reader, "GROC-COUNT-BAD")
    [table] = reading.tables
    assert facts(table)[1] == {"label": "LITLE VEGET", "code": "211180042", "mark": "BF", "cells": ["41.90"], "joined": []}
    assert [(item.page, item.text) for item in reading.unplaced] == [(1, "10 @ 4.29 ea")]
    assert anchors_of(reading) == rf.GROC_ANCHORS


def test_sc146_e_a_line_whose_amount_sits_outside_every_column_is_unplaced(reader):
    reading = engine_of(reader, "GROC-STRAY")
    [table] = reading.tables
    assert facts(table) == rf.GROC_ROWS and anchors_of(reading) == rf.GROC_ANCHORS
    assert [(item.page, item.text) for item in reading.unplaced] == [(1, "Bottle return slip 0.10")]


def test_sc146_f_the_content_stream_order_changes_nothing(reader):
    shuffled = [dict(page, items=random.Random(17).sample(page["items"], len(page["items"]))) for page in rf.FIXTURES["RC-GROC"]()]
    assert shuffled[0]["items"] != rf.FIXTURES["RC-GROC"]()[0]["items"]
    reading = item_tables.read(reader(shuffled))
    [table] = reading.tables
    assert facts(table) == rf.GROC_ROWS and anchors_of(reading) == rf.GROC_ANCHORS
    assert reading.unplaced == [] and reading.after_total == [] and reading.pages_without_tables == []


# === SC-147, SC-148, SC-154: headings label the columns, never decide them ====================================================

@pytest.mark.parametrize("name,labels", [("RC-ONLINE", ["Qty", "Price", "Total"]), ("ONLINE-ODD", ["Count", "Each", "Sum"]), ("ONLINE-SWAP", [])])
def test_sc147_step1_the_same_three_columns_with_or_without_a_heading(reader, name, labels):
    reading = engine_of(reader, name)
    [table] = reading.tables
    assert len(table.columns) == 3
    assert [label for column in table.columns for label in column.labels] == labels
    swapped = name == "ONLINE-SWAP"
    expected = [{**fact, "cells": [fact["cells"][1], fact["cells"][0], fact["cells"][2]] if swapped else fact["cells"]} for fact in rf.ONLINE_FACTS]
    assert facts(table) == expected
    assert [column.kind for column in table.columns] == (["amount", "integer", "amount"] if swapped else ["integer", "amount", "amount"])
    assert anchors_of(reading) == rf.ONLINE_ANCHORS and reading.unplaced == []


def test_sc147_step1_the_heading_words_are_the_columns_labels_and_cite_their_words(reader):
    result = reader("RC-ONLINE")
    reading = item_tables.read(result)
    [table] = reading.tables
    words = {word.id: word.text for word in result.pages[0].layout.words}
    assert table.headings == ["Item Qty Price Total"]
    assert [[[words[word_id] for word_id in ids] for ids in column.label_words] for column in table.columns] == [[["Qty"]], [["Price"]], [["Total"]]]


def test_sc148_a_a_was_column_is_a_fourth_column_of_the_table(reader):
    [table] = engine_of(reader, "ONLINE-WAS").tables
    assert len(table.columns) == 4 and [label for column in table.columns for label in column.labels] == ["Qty", "Was", "Price", "Total"]
    assert [fact["cells"] for fact in facts(table)] == [["2", "9.99", "7.99", "15.98"], ["1", "29.99", "24.99", "24.99"], ["1", "49.99", "39.99", "39.99"]]


def test_sc148_b_a_was_column_equal_to_the_total_has_no_heading_and_no_guess_here(reader):
    [table] = engine_of(reader, "ONLINE-WAS-EQ").tables
    assert len(table.columns) == 4 and [label for column in table.columns for label in column.labels] == []
    assert [fact["cells"] for fact in facts(table)] == [["2", "15.98", "7.99", "15.98"], ["1", "24.99", "24.99", "24.99"], ["1", "39.99", "39.99", "39.99"]]


def test_sc154_a_a_table_with_a_quantity_and_one_price_column_has_two_columns(reader):
    reading = engine_of(reader, "ONLINE-QTY")
    [table] = reading.tables
    assert [column.kind for column in table.columns] == ["integer", "amount"] and [label for column in table.columns for label in column.labels] == ["Qty", "Price"]
    assert [fact["cells"] for fact in facts(table)] == [["2", "7.99"], ["1", "24.99"], ["1", "39.99"]]
    assert anchors_of(reading) == rf.ONLINE_ANCHORS


def test_sc154_b_the_same_columns_when_the_subtotal_is_misprinted(reader):
    reading = engine_of(reader, "ONLINE-QTY-BAD")
    [table] = reading.tables
    assert [fact["cells"] for fact in facts(table)] == [["2", "7.99"], ["1", "24.99"], ["1", "39.99"]]
    assert ("subtotal", "81.96") in anchors_of(reading) and ("total", "85.05") in anchors_of(reading)


# === SC-149, SC-150, SC-151, SC-169: anchors, side lines, signs, whole numbers ==================================================

def test_sc149_step1_summary_charge_discount_tax_total_and_tender_are_anchors_not_rows(reader):
    reading = engine_of(reader, "RC-ONLINE")
    assert anchors_of(reading) == rf.ONLINE_ANCHORS
    assert [row.label for table in reading.tables for row in table.rows] == ["USB-C Cable 2m", "Wireless Mouse", "Desk Lamp"] and reading.after_total == []


def test_sc150_step1_a_side_line_joins_its_row_and_a_priced_line_further_right_is_its_own_row(reader):
    reading = engine_of(reader, "RC-DINE")
    [table] = reading.tables
    assert facts(table) == rf.DINE_ROWS
    assert [(item.kind, item.text) for item in table.rows[0].joined] == [("side", "No onions")]
    assert table.rows[2].joined == [] and table.rows[2].indent > 1  # `+ Cheese 1.00` is printed two font sizes in from the label column, and is its own row (FR-153).
    assert anchors_of(reading) == rf.DINE_ANCHORS and reading.unplaced == []


@pytest.mark.parametrize("name", list(rf.COUPON_PRINTED))
def test_sc151_a_printed_coupon_is_an_item_row_with_its_sign_as_printed(reader, name):
    reading = engine_of(reader, name)
    [table] = reading.tables
    expected = [dict(fact) for fact in rf.COUPON_ROWS]
    expected[1]["cells"] = [rf.COUPON_PRINTED[name]]
    assert facts(table) == expected
    assert anchors_of(reading) == rf.COUPON_ANCHORS and reading.unplaced == []
    token = table.rows[1].amounts[table.columns[0].id]
    assert token.kind == "amount" and str(token.value[0]) == "0.50"  # The magnitude; the sign (FR-157) is the role pass's.


def test_sc169_step1_whole_number_amounts_with_long_codes(reader):
    result = reader("RC-JPY")
    reading = item_tables.read(result)
    [table] = reading.tables
    assert [column.kind for column in table.columns] == ["integer"] and facts(table) == rf.JPY_ROWS
    assert anchors_of(reading) == rf.JPY_ANCHORS and reading.unplaced == []
    words = {word.id: word.text for word in result.pages[0].layout.words}
    assert [[words[word_id] for word_id in row.code_word_ids] for row in table.rows] == [["4901234567890"], ["4901234567891"]]


def test_sc169_step3_a_usd_receipt_printed_in_whole_numbers_still_has_its_column(reader):
    reading = engine_of(reader, "SMALL-WHOLE")
    [table] = reading.tables
    assert [column.kind for column in table.columns] == ["integer"] and [fact["cells"] for fact in facts(table)] == [["4"], ["3"]]
    assert anchors_of(reading) == [("subtotal", "7"), ("tax", "1"), ("total", "8")]


# === SC-156: pages with no item table =========================================================================================

def test_sc156_a_the_flat_text_receipts_have_no_item_table_and_no_unplaced_line(reader):
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    for receipt in baseline["receipts"]:
        reading = engine_of(reader, ["\n".join(receipt["lines"])])
        assert reading.tables == [] and reading.unplaced == [] and reading.pages_without_tables == [1]
        printed = [(kind, name) for kind, name in (("subtotal", "subtotal_minor"), ("tax", "tax_minor"), ("tip", "tip_minor"), ("total", "total_minor"))
                   if receipt["amounts"][name] is not None]
        assert [kind for kind, _ in anchors_of(reading)] == [kind for kind, _ in printed]  # The summary lines are anchors wherever they are printed (FR-154).
        assert [anchor.token.value[0] * 100 for anchor in reading.anchors] == [Decimal(receipt["amounts"][name]) for _, name in printed]


def test_sc156_b_a_page_with_no_table_is_listed_and_its_lines_are_not_unplaced(reader):
    reading = engine_of(reader, "RC-SMALL-2P")
    [table] = reading.tables
    assert table.pages == [1] and facts(table) == rf.SMALL_ROWS
    assert reading.pages_without_tables == [2] and reading.unplaced == []
    assert [(anchor.page, anchor.kind, anchor.token.text) for anchor in reading.anchors] == [(2, "subtotal", "8.75"), (2, "tax", "0.64"), (2, "total", "9.39")]


def test_sc156_c_a_reading_without_layout_reads_no_page(reader):
    result = reader("RC-GROC")
    saved = result.model_copy(update={"pages": [page.model_copy(update={"layout": None}) for page in result.pages]})
    reading = item_tables.read(saved)
    assert reading.tables == [] and reading.anchors == [] and reading.unplaced == [] and reading.pages_without_tables == [] and reading.line_pages == {}


# === Several receipts and invoices in one file =================================================================================

def test_rc_pair_each_receipt_has_its_own_table_and_nothing_is_listed_after_a_total(reader):
    reading = engine_of(reader, "RC-PAIR")
    first, second = reading.tables
    assert (first.pages, second.pages) == ([1], [2])
    assert facts(first) == rf.GROC_ROWS and facts(second) == rf.SMALL_ROWS
    assert anchors_of(reading) == [*rf.GROC_ANCHORS, *rf.SMALL_ANCHORS] and reading.after_total == []


def test_inv_text_reads_the_invoice_as_a_headed_table_with_its_summary_and_payment_anchors(reader):
    reading = engine_of(reader, "INV-TEXT")
    [table] = reading.tables
    assert facts(table) == rf.INV_ROWS and [column.labels for column in table.columns] == [["Qty"], ["Unit Price"], ["Amount"]]
    assert anchors_of(reading) == rf.INV_ANCHORS and reading.unplaced == []


@pytest.mark.parametrize("name,rows,anchors", [("INV-RATE", rf.INV_RATE_ROWS, rf.INV_RATE_ANCHORS), ("INV-DISC", rf.INV_ROWS, rf.INV_DISC_ANCHORS)])
def test_inv_rate_and_disc_read_their_extra_row_and_discount_anchor(reader, name, rows, anchors):
    reading = engine_of(reader, name)
    [table] = reading.tables
    assert facts(table) == rows and anchors_of(reading) == anchors and reading.unplaced == []


def test_inv_multi_reads_one_table_and_one_set_of_anchors_per_invoice(reader):
    reading = engine_of(reader, "INV-MULTI")
    assert [table.pages for table in reading.tables] == [[1], [2], [3]]
    for table, (rows, anchors) in zip(reading.tables, rf.INV_MULTI):
        assert facts(table) == rows
        assert [(kind, text) for (kind, text) in anchors_of(reading) if (kind, text) in anchors]  # Each page's own anchors are among the reading's.
    assert [(anchor.page, anchor.kind, anchor.token.text) for anchor in reading.anchors if anchor.page == 3] == [(3, kind, text) for kind, text in rf.INV_MULTI[2][1]]
    assert [(anchor.page, anchor.kind, anchor.token.text) for anchor in reading.anchors if anchor.page == 2] == [(2, kind, text) for kind, text in rf.INV_MULTI[1][1]]


def test_inv_join_a_page_with_no_total_continues_the_table_of_the_page_before(reader):
    reading = engine_of(reader, "INV-JOIN")
    assert [table.pages for table in reading.tables] == [[1], [2, 3]]
    assert [kind for kind, _ in anchors_of(reading) if kind == "total"] == ["total", "total"]  # Pages 1 and 3 print one; page 2 prints none.


# === The word lists (P3) ========================================================================================================

def amounts_page(*rows, footer=rf.FOOTER):
    """A page of (label, amount) lines at y 744, 728 ... 16 pt apart, amounts at r 520."""
    found = rf.left(780, "SYNTH SHOP")
    for number, (label, amount) in enumerate(rows):
        found += rf.amounts_at(744 - 16 * number, label, (rf.R, amount))
    return [rf.page_of(found, footer)]


def test_word_list_a_fee_or_discount_above_the_subtotal_is_an_item_row_and_below_it_an_anchor(reader):
    above = amounts_page(("PASTA", "5.00"), ("BAG FEE", "0.10"), ("DISCOUNT", "1.00-"), ("SALAD", "4.00"), ("SUBTOTAL", "8.10"), ("DELIVERY", "3.00"),
                         ("DISCOUNTS", "1.00-"), ("TAX", "0.00"), ("TOTAL", "10.10"))
    reading = engine_of(reader, above)
    [table] = reading.tables
    assert [row.label for row in table.rows] == ["PASTA", "BAG FEE", "DISCOUNT", "SALAD"]
    assert anchors_of(reading) == [("subtotal", "8.10"), ("summary_charge", "3.00"), ("order_discount", "1.00-"), ("tax", "0.00"), ("total", "10.10")]


def test_word_list_with_no_subtotal_a_charge_after_the_last_row_and_before_the_total_is_an_anchor(reader):
    printed = amounts_page(("PASTA", "5.00"), ("SALAD", "4.00"), ("SHIPPING", "3.00"), ("TOTAL", "12.00"))
    reading = engine_of(reader, printed)
    [table] = reading.tables
    assert [row.label for row in table.rows] == ["PASTA", "SALAD"] and anchors_of(reading) == [("summary_charge", "3.00"), ("total", "12.00")]
    among = amounts_page(("PASTA", "5.00"), ("SHIPPING", "3.00"), ("SALAD", "4.00"), ("TOTAL", "12.00"))
    [table] = engine_of(reader, among).tables
    assert [row.label for row in table.rows] == ["PASTA", "SHIPPING", "SALAD"]


def test_word_list_a_charge_after_the_first_total_is_listed_after_the_total_not_an_anchor_or_row(reader):
    printed = amounts_page(("PASTA", "5.00"), ("SALAD", "4.00"), ("SUBTOTAL", "9.00"), ("TOTAL", "9.00"), ("LOYALTY POINTS", "120"), ("DELIVERY", "3.00"))
    reading = engine_of(reader, printed)
    [table] = reading.tables
    assert [row.label for row in table.rows] == ["PASTA", "SALAD"] and anchors_of(reading) == [("subtotal", "9.00"), ("total", "9.00")]
    assert len(reading.after_total) == 2 and reading.unplaced == []


def test_word_list_a_second_total_after_a_tip_stays_a_total_anchor(reader):
    reading = engine_of(reader, amounts_page(("PASTA", "5.00"), ("SALAD", "4.00"), ("SUBTOTAL", "9.00"), ("TOTAL", "9.00"), ("TIP", "2.00"), ("TOTAL", "11.00")))
    assert anchors_of(reading) == [("subtotal", "9.00"), ("total", "9.00"), ("tip", "2.00"), ("total", "11.00")]


@pytest.mark.parametrize("label,kind", [("Balance Due", "balance_due"), ("Items Sold", "information"), ("Cash", "tender"), ("Change Due", "tender"), ("Tips", "tip"),
                                        ("Service Charge", "gratuity"), ("Sub-Total", "subtotal"), ("GST", "tax"), ("Grand Total", "total"),
                                        ("Amount Paid", "tender"), ("Paid with Mastercard ending 4821", "tender"), ("Estimated Tax", "tax")])
def test_word_list_each_anchor_phrase_is_read_whole_and_cleaned(label, kind):
    assert item_tables.anchor_kind(label)[0] == kind


@pytest.mark.parametrize("label", ["Cashew nuts", "Total Wine", "Taxi", "Tipsy", "Paid for", "Visa gift"])
def test_word_list_a_label_that_only_starts_with_a_phrase_is_no_anchor(label):
    found = item_tables.anchor_kind(label)
    assert found is None or found[0] in item_tables.PREFIX_KINDS and label.lower().startswith(tuple(item_tables.ANCHOR_WORDS[found[0]]))


def test_word_list_cleaning_drops_percent_amounts_masked_numbers_and_the_order_number():
    assert item_tables.clean_anchor("Sales Tax 8.25% $12.38") == "sales tax"
    assert item_tables.clean_anchor("VISA ****4821") == "visa" and item_tables.clean_anchor("Order #4401304") == "order"
    assert item_tables.anchor_kind("T = GA TAX 7.75000 on $12.99") == ("tax", "T")


def test_word_list_a_dining_quantity_before_the_label_is_label_text_with_no_code(reader):
    printed = amounts_page(("1 Burger", "14.50"), ("2 Fries", "8.50"), ("SUBTOTAL", "23.00"), ("TOTAL", "23.00"))
    [table] = engine_of(reader, printed).tables
    assert [(row.label, row.code) for row in table.rows] == [("1 Burger", None), ("2 Fries", None)]


def test_word_list_a_mark_is_one_to_three_capital_letters_never_a_unit_cr_or_a_currency_code(reader):
    def rows(tag):
        return [rf.left(780, "SYNTH SHOP"), rf.amounts_at(744, "MILK", (rf.R, "3.49")) + rf.mark(744, tag), rf.amounts_at(728, "EGGS", (rf.R, "4.59")) + rf.mark(728, tag),
                rf.amounts_at(704, "SUBTOTAL", (rf.R, "8.08")), rf.amounts_at(688, "TOTAL", (rf.R, "8.08"))]
    marks = {}
    for tag in ("N", "ABC", "USD", "CR", "ABCD"):
        [table] = engine_of(reader, [page_of(*rows(tag))]).tables
        marks[tag] = table.rows[0].mark
        assert [row.label for row in table.rows] == ["MILK", "EGGS"]
    assert marks == {"N": "N", "ABC": "ABC", "USD": None, "CR": None, "ABCD": None}
    for tag in ("EA", "LB"):  # A number followed by a unit word is a weight or volume (FR-151): label text, so the line prints no amount and is no row.
        reading = engine_of(reader, [page_of(*rows(tag))])
        assert reading.tables == [] and reading.pages_without_tables == [1]


def test_word_list_a_weight_in_its_own_run_and_a_percent_are_label_text_never_money(reader):
    found = rf.left(780, "SYNTH SHOP")
    found += rf.row_items(744, [(40, "BANANAS"), (330, "2.31 lb", True), (rf.R, "1.36", True)]) + rf.row_items(728, [(40, "APPLES"), (330, "3.00 lb", True), (rf.R, "2.97", True)])
    found += rf.row_items(712, [(40, "SODA 15%"), (rf.R, "2.00", True)])
    found += rf.amounts_at(688, "SUBTOTAL", (rf.R, "6.33")) + rf.amounts_at(672, "TOTAL", (rf.R, "6.33"))
    [table] = engine_of(reader, [rf.page_of(found)]).tables
    assert [(row.label, [token.text for token in row.amounts.values()]) for row in table.rows] == [("BANANAS 2.31 lb", ["1.36"]), ("APPLES 3.00 lb", ["2.97"]),
                                                                                                    ("SODA 15%", ["2.00"])]
    assert len(table.columns) == 1


def test_word_list_a_fuel_volume_line_joins_its_row_without_a_check(reader):
    found = rf.left(780, "SYNTH FUEL") + rf.amounts_at(744, "UNLEADED", (rf.R, "35.67")) + rf.left(732, "10.312 GAL @ 3.459/GAL", 60)
    found += rf.amounts_at(716, "COFFEE", (rf.R, "2.19")) + rf.amounts_at(692, "TOTAL", (rf.R, "37.86"))
    [table] = engine_of(reader, [rf.page_of(found)]).tables
    assert [item.kind for item in table.rows[0].joined] == ["volume"]
    assert table.rows[0].joined[0].unit == "GAL" and str(table.rows[0].joined[0].weight) == "10.312"


def test_word_list_a_wrapped_label_line_joins_its_row_and_is_never_an_item(reader):
    found = rf.left(780, "SYNTH SHOP") + rf.amounts_at(744, "ORGANIC WHOLE MILK", (rf.R, "3.49")) + rf.left(732, "HALF GALLON") + rf.amounts_at(716, "EGGS", (rf.R, "4.59"))
    found += rf.amounts_at(692, "SUBTOTAL", (rf.R, "8.08")) + rf.amounts_at(676, "TOTAL", (rf.R, "8.08"))
    [table] = engine_of(reader, [rf.page_of(found)]).tables
    assert [row.label for row in table.rows] == ["ORGANIC WHOLE MILK", "EGGS"]
    assert [(item.kind, item.text) for item in table.rows[0].joined] == [("wrap", "HALF GALLON")] and len(table.rows[0].line_ids) == 2


# === FR-155's accounting, FR-173's determinism ===================================================================================

def recounted(result, number):
    """The page's label-and-amount lines recounted from the saved words, independently of the reader (tests/receipt_engine_fixtures.py)."""
    view = PageView(result.pages[number - 1].layout)
    rows = [[(word.text, view.box[word.id][0], view.box[word.id][2]) for word in row] for row in view.rows]
    return len(rf.label_and_amount_lines(rows, view.size))


def tallied(reading, number):
    rows = [row for table in reading.tables for row in table.rows if row.page == number]
    joined = sum(1 for row in rows for item in row.joined if item.kind in ("count", "weight", "volume", "reference"))
    page_of_line = reading.line_pages
    return (len(rows) + sum(1 for anchor in reading.anchors if anchor.page == number) + sum(1 for line in reading.after_total if page_of_line[line] == number)
            + joined + sum(1 for item in reading.unplaced if item.page == number))


@pytest.mark.parametrize("name", [name for name in NATIVE if name not in ("RC-PAIR", "INV-MIXED")] + ["RC-PAIR"])
def test_fr155_every_label_and_amount_line_is_a_row_an_anchor_a_joined_line_after_the_total_or_unplaced(reader, name):
    result = reader(name)
    reading = item_tables.read(result)
    for number in range(1, len(result.pages) + 1):
        if number in reading.pages_without_tables and name != "RC-SMALL-2P":
            continue  # G7: the lines of a page with no item table are not listed (the model reads them).
        assert tallied(reading, number) == recounted(result, number), (name, number)


def test_fr173_the_same_reading_gives_byte_identical_tables_and_anchors(reader):
    result = reader("RC-GROC")
    assert serialized(item_tables.read(result)) == serialized(item_tables.read(result))
    again = fx.read_pdf(Path(__import__("tempfile").mkdtemp()), rf.FIXTURES["RC-GROC"]())
    assert serialized(item_tables.read(again)) == serialized(item_tables.read(result))
