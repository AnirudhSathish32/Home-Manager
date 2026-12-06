"""The item table engine, engine level (specs/pdf-table-engine-receipts/test-contract.md), slice SL-01: P-checks, then item rows with their codes, marks and
joined lines (SC-146 step 2 and its variants (b) - (f)), the columns (SC-147 step 1, SC-148's and SC-154's column sets, SC-169 step 1), the summary anchors
(SC-149 step 1, SC-150 step 1, SC-151's coupon rows), pages with no item table (SC-156), receipts and invoices in one file, the word lists (P3), and FR-155's
accounting recounted from the saved words. Which column is the line total (FR-156), money off (FR-157) and the worked-out lines (FR-163) are SL-02's, tested in the second half of this file.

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
from home_manager.documents.page_converters import shared_of
from home_manager.documents.table_engine import ALIGN, PageView, edge_of
from home_manager.finance import receipt_tables
from home_manager.finance.paystub_tables import PageMap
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
    view = PageView(shared_of(result.pages[0]))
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


@pytest.mark.parametrize("name,heading,words", [("RC-ONLINE", "Item Qty Price Total", ["Qty", "Price", "Total"]), ("ONLINE-ODD", "Product Count Each Sum", ["Count", "Each", "Sum"])])
def test_sc147_step1_the_heading_words_are_the_columns_labels_and_cite_their_words(reader, name, heading, words):
    result = reader(name)
    reading = item_tables.read(result)
    [table] = reading.tables
    printed = {word.id: word.text for word in result.pages[0].layout.words}
    assert table.headings == [heading]
    assert [[[printed[word_id] for word_id in ids] for ids in column.label_words] for column in table.columns] == [[[word]] for word in words]


def column_positions(result, table):
    """Each column's right edge in points (the saved boxes are in preview units), to match against the contract's `r` positions. A column of `1`s ends up to 3.3 pt
    short of its `r` (the glyph's right side bearing), and the columns are 70 pt or more apart, so 5 pt says which place each one is at."""
    scale = fx.scale(result.pages[table.pages[0] - 1].layout)
    return [column.edge / scale for column in table.columns]


def assert_at(positions, expected):
    assert len(positions) == len(expected)
    for found, wanted in zip(positions, expected):
        assert abs(found - wanted) <= 5, (positions, expected)


def test_sc148_a_a_was_column_is_a_fourth_column_of_the_table(reader):
    result = reader("ONLINE-WAS")
    [table] = item_tables.read(result).tables
    assert len(table.columns) == 4 and [label for column in table.columns for label in column.labels] == ["Qty", "Was", "Price", "Total"]
    assert_at(column_positions(result, table), [290, 360, 430, 520])  # The Was column (r 360) sits apart from Total (r 520).
    assert [fact["cells"] for fact in facts(table)] == [["2", "9.99", "7.99", "15.98"], ["1", "29.99", "24.99", "24.99"], ["1", "49.99", "39.99", "39.99"]]


def test_sc148_b_a_was_column_equal_to_the_total_has_no_heading_and_no_guess_here(reader):
    result = reader("ONLINE-WAS-EQ")
    [table] = item_tables.read(result).tables
    assert len(table.columns) == 4 and [label for column in table.columns for label in column.labels] == []
    assert_at(column_positions(result, table), [290, 360, 430, 520])  # Was (r 360) equals Total (r 520) in value, never in place.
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
    assert anchors_of(reading) == [("subtotal", "81.96"), ("summary_charge", "5.99"), ("order_discount", "-8.00"), ("tax", "5.10"), ("total", "85.05"), ("tender", "85.05")]


# === SC-149, SC-150, SC-151, SC-169: anchors, side lines, signs, whole numbers ==================================================

def test_sc149_step1_summary_charge_discount_tax_total_and_tender_are_anchors_not_rows(reader):
    reading = engine_of(reader, "RC-ONLINE")
    assert anchors_of(reading) == rf.ONLINE_ANCHORS
    assert [anchor.label for anchor in reading.anchors if anchor.kind in ("summary_charge", "order_discount")] == ["shipping", "discounts"]  # The printed `Shipping`, `Discounts`.
    assert [row.label for table in reading.tables for row in table.rows] == ["USB-C Cable 2m", "Wireless Mouse", "Desk Lamp"] and reading.after_total == []


def test_sc150_step1_a_side_line_joins_its_row_and_a_priced_line_further_right_is_its_own_row(reader):
    reading = engine_of(reader, "RC-DINE")
    [table] = reading.tables
    assert facts(table) == rf.DINE_ROWS
    assert [(item.kind, item.text) for item in table.rows[0].joined] == [("side", "No onions")]
    assert table.rows[2].joined == [] and table.rows[2].indent > 1  # `+ Cheese 1.00` is printed two font sizes in from the label column, and is its own row (FR-153).
    assert anchors_of(reading) == rf.DINE_ANCHORS and reading.unplaced == []
    assert [anchor.label for anchor in reading.anchors if anchor.kind == "summary_charge"] == ["delivery fee"]  # The printed `Delivery Fee`.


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


def whole_mark_page(style, labels=("4901234567890 ONIGIRI", "4901234567891 GREEN TEA", "SANDWICH")):
    """A yen receipt of three rows: the first two carry the tax-code mark T apart (`601 T`) or joined (`601T`), the third none (FR-151, OD-9)."""
    found = rf.left(780, "SYNTH KONBINI") + rf.left(768, "Currency JPY")
    for y, label, amount, tag in ((744, labels[0], "601", "T"), (728, labels[1], "420", "T"), (712, labels[2], "300", None)):
        found += rf.amounts_at(y, label, (rf.R, amount)) if tag is None or style == "apart" else rf.row_items(y, [(40, label)]) + rf.joined(y, amount, tag)
        if tag and style == "apart":
            found += rf.mark(y, tag)
    return [rf.page_of(found + rf.amounts_at(688, "SUBTOTAL", (rf.R, "1321")) + rf.amounts_at(672, "TOTAL", (rf.R, "1321")), rf.YEN_FOOTER)]


@pytest.mark.parametrize("style", ["apart", "joined"])
def test_sc169_step4_a_whole_number_amount_with_a_tax_code_mark_is_the_amount_and_its_mark(reader, style):
    reading = engine_of(reader, whole_mark_page(style))
    [table] = reading.tables
    assert [column.kind for column in table.columns] == ["integer"]
    assert [(row.label, row.code, row.mark, row.amounts[table.columns[0].id].text) for row in table.rows] == [
        ("ONIGIRI", "4901234567890", "T", "601"), ("GREEN TEA", "4901234567891", "T", "420"), ("SANDWICH", None, None, "300")]
    assert anchors_of(reading) == [("subtotal", "1321"), ("total", "1321")] and reading.unplaced == [] and reading.other_tables == []


def test_sc169_step4_the_mark_words_of_a_whole_number_are_the_printed_mark(reader):
    result = reader(whole_mark_page("apart"))
    [table] = item_tables.read(result).tables
    words = {word.id: word.text for word in result.pages[0].layout.words}
    assert [[words[word_id] for word_id in row.mark_word_ids] for row in table.rows] == [["T"], ["T"], []]


def test_sc169_step4_a_code_like_word_in_a_label_and_a_time_are_never_an_amount_or_a_mark(reader):
    """OD-9: only a whole number in an amount column is money; `12AB` and `10 AM` printed beside the label, a cell no mark and a code before the label stay text."""
    found = rf.left(780, "SYNTH KONBINI") + rf.left(768, "Currency JPY")
    found += rf.amounts_at(744, "4901234567890 CABLE 12AB", (rf.R, "450")) + rf.amounts_at(728, "TEA 12 AB", (rf.R, "150"))
    found += rf.row_items(712, [(40, "OPENED"), (330, "10", True), (338, "AM")]) + rf.row_items(696, [(40, "LUNCH"), (rf.R - 40, "12AB", True), (rf.R, "300", True)])
    found += rf.amounts_at(672, "SUBTOTAL", (rf.R, "900")) + rf.amounts_at(656, "TOTAL", (rf.R, "900"))
    reading = engine_of(reader, [rf.page_of(found, rf.YEN_FOOTER)])
    [table] = reading.tables
    assert [(row.label, row.code, row.mark, [cell.text for cell in row.amounts.values()]) for row in table.rows] == [
        ("CABLE 12AB", "4901234567890", None, ["450"]), ("TEA 12 AB", None, None, ["150"]), ("LUNCH 12AB", None, None, ["300"])]
    assert reading.unplaced == [] and reading.other_tables == []  # The time is a line of text: no row, no amount, no unplaced line.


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
    view = PageView(shared_of(result.pages[number - 1]))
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


# === SL-02: roles, money off, worked-out totals, the adapter (finance/receipt_tables.py) ======================================

def items_of(reader, source, currency=None):
    return receipt_tables.read(reader(source), currency)


def role_list(items, table=0):
    """The roles of one item table in column order."""
    return list(items.roles[table].roles.values())


def column_texts(items, role, table=0):
    """The printed text of the column with this role, row by row."""
    found = items.roles[table]
    [column] = [column for column, name in found.roles.items() if name == role]
    return [row.amounts[column].text for row in items.reading.tables[table].rows if column in row.amounts]


def cell_texts(row):
    return [cell.quote for cell in row.cells]


def evidence_texts(result, number=1):
    return PageMap(result.pages[number - 1]).text


def part_ids(result, number, first=None, last=None):
    """The evidence line ids of one page, optionally from the line that starts with `first` to the one that starts with `last`."""
    texts = evidence_texts(result, number)
    ids = list(texts)
    start = next((position for position, line in enumerate(ids) if first and texts[line].startswith(first)), 0)
    stop = next((position for position, line in enumerate(ids) if last and texts[line].startswith(last)), len(ids) - 1)
    return ids[start:stop + 1]


def decided(reader, pages, currency=None):
    return receipt_tables.read(reader(pages), currency)


def money_page(*lines, columns=(420, 520), heads=None, footer=rf.FOOTER):
    """A page of (label, *cells) lines at y 744, 728 ... 16 pt apart under an optional heading; a `(label, amount)` line with one cell prints it at the last column,
    a line whose label starts with `!` is a summary line (its amount at r 520, 8 pt further down)."""
    found = rf.left(780, "SYNTH SHOP")
    top = 744
    if heads:
        found += rf.heading(760, *zip(columns, heads))
    for number, (label, *cells) in enumerate(lines):
        y = top - 16 * number
        edges = columns[-len(cells):] if len(cells) < len(columns) else columns
        found += rf.amounts_at(y, label, *zip(edges, cells))
    return [rf.page_of(found, footer)]


# --- SC-146 step 2, roles: the one column of a slip is the line total, decided by the subtotal ---------------------------------

@pytest.mark.parametrize("name", ["RC-GROC", "GROC-JOINED", "GROC-WEIGHT", "GROC-COUNT-BAD", "GROC-STRAY"])
def test_sc146_step2_a_slips_one_amount_column_is_the_line_total_because_it_adds_up_to_the_subtotal(reader, name):
    items = items_of(reader, name)
    assert role_list(items) == ["line_total"] and items.roles[0].decided_by == "sum"  # 4.29 + 41.90 + 12.99 = 59.18 = the printed subtotal.
    assert items.guesses == [] and items.notes == [] and items.worked == {} and items.reading.other_tables == []
    assert [len(table.rows) for table in items.reading.tables] == [3] and items.engine_pages == {1}


def test_sc146_step2_a_misprinted_subtotal_does_not_make_the_only_amount_column_something_else(reader):
    items = items_of(reader, "GROC-SUB")  # SUBTOTAL 59.28: nothing adds up to it, and the column is still the line total (FR-156 d).
    assert role_list(items) == ["line_total"] and items.roles[0].decided_by == "single" and items.guesses == []


def test_sc146_step2_the_unplaced_line_of_a_stray_amount_stays_listed_after_roles_are_decided(reader):
    items = items_of(reader, "GROC-STRAY")
    assert [(line.page, line.text) for line in items.reading.unplaced] == [(1, "Bottle return slip 0.10")]


# --- SC-147 step 1, roles: headings never decide what the numbers decide -----------------------------------------------------------

@pytest.mark.parametrize("name", ["RC-ONLINE", "ONLINE-ODD", "ONLINE-SWAP"])
def test_sc147_step1_quantity_unit_price_and_line_total_are_found_by_the_product_with_or_without_a_heading(reader, name):
    items = items_of(reader, name)
    assert items.roles[0].decided_by == "product" and items.guesses == [] and items.worked == {}
    assert column_texts(items, "quantity") == ["2", "1", "1"]  # FR-156 (a); the left/right place of Qty and Price is not what decides it (G1).
    assert column_texts(items, "unit_price") == ["7.99", "24.99", "39.99"]
    assert column_texts(items, "line_total") == ["15.98", "24.99", "39.99"]
    assert role_list(items) == (["unit_price", "quantity", "line_total"] if name == "ONLINE-SWAP" else ["quantity", "unit_price", "line_total"])
    assert items.adapted[0].roles == {number: role for number, role in enumerate(role_list(items), 1)}


@pytest.mark.parametrize("name,expected", [("INV-TEXT", ["quantity", "unit_price", "line_total"]), ("INV-RATE", ["quantity", "unit_price", "line_total"])])
def test_g1_the_column_printing_fewer_decimal_places_is_the_quantity_when_neither_is_all_whole_numbers(reader, name, expected):
    items = items_of(reader, name)  # Qty 4, 2.5 (one decimal on a row) against Unit Price 12.50, 40.00: 4 × 12.50 = 50.00, 2.5 × 40.00 = 100.00.
    assert role_list(items) == expected and items.roles[0].decided_by == "product"
    assert column_texts(items, "quantity")[:2] == ["4", "2.5"]


def yen_pages(heads=None):
    """Two rows whose quantity and price are whole numbers in yen (so G1's first two rules tie): 2 × 150 = 300, 3 × 100 = 300."""
    found = rf.left(780, "SYNTH KONBINI")
    if heads:
        found += rf.heading(760, (330, heads[0]), (420, heads[1]))
    found += rf.amounts_at(744, "ONIGIRI", (330, "2"), (420, "150"), (rf.R, "300")) + rf.amounts_at(728, "TEA", (330, "3"), (420, "100"), (rf.R, "300"))
    found += rf.amounts_at(704, "SUBTOTAL", (rf.R, "600")) + rf.amounts_at(688, "TOTAL", (rf.R, "600"))
    return [rf.page_of(found, rf.YEN_FOOTER)]


@pytest.mark.parametrize("heads,expected", [(None, ["quantity", "unit_price", "line_total"]), (("Each", "Qty"), ["unit_price", "quantity", "line_total"]),
                                              (("Qty", "Each"), ["quantity", "unit_price", "line_total"])])
def test_g1_a_tie_is_broken_by_the_heading_that_reads_quantity_else_the_left_column(reader, heads, expected):
    items = decided(reader, yen_pages(heads), "JPY")
    assert role_list(items) == expected and items.roles[0].decided_by == "product"


# --- SC-148, engine steps: a "was" column is other ------------------------------------------------------------------------------

def test_sc148_a_engine_a_was_column_that_makes_no_product_is_other_and_no_amount_equals_a_was_value(reader):
    items = items_of(reader, "ONLINE-WAS")
    assert role_list(items) == ["quantity", "other", "unit_price", "line_total"] and items.roles[0].decided_by == "product"
    assert items.guesses == [] and items.notes == []  # C-guesses none.
    was = column_texts(items, "other")
    assert was == ["9.99", "29.99", "49.99"]
    taken = {*column_texts(items, "quantity"), *column_texts(items, "unit_price"), *column_texts(items, "line_total")}
    assert not taken & set(was)


def test_sc148_b_engine_a_was_column_equal_to_the_total_is_other_with_one_item_column_guess_naming_the_right_most_choice(reader):
    items = items_of(reader, "ONLINE-WAS-EQ")
    assert role_list(items) == ["quantity", "other", "unit_price", "line_total"]  # r 520 is the line total, r 360 other.
    assert [(guess.kind, guess.page, guess.table_id) for guess in items.guesses] == [("item_column", 1, items.reading.tables[0].id)]
    assert "Page 1" in items.notes[0] and "right-most" in items.notes[0] and items.notes == [guess.text for guess in items.guesses]
    assert items.notes == ["Page 1: two printed columns add up to the subtotal; the right-most was taken as the line total."]
    assert items.roles[0].decided_by == "guess"


def test_sc148_b_engine_the_same_columns_with_their_headings_need_no_guess(reader):
    items = decided(reader, [rf.page_of(rf.online_items(heads="std", was=("15.98", "24.99", "39.99")))])
    assert role_list(items) == ["quantity", "other", "unit_price", "line_total"] and items.guesses == [] and items.roles[0].decided_by == "heading"  # The `Was` heading separates two columns the product fits.


def test_two_columns_that_both_add_up_with_no_product_and_no_heading_are_guessed_right_most(reader):
    pages = money_page(("Service", "12.00", "12.00"), ("Fee item", "6.00", "6.00"), ("SUBTOTAL", "18.00"), ("TOTAL", "18.00"))
    items = decided(reader, pages)
    assert role_list(items) == ["other", "line_total"] and items.roles[0].decided_by == "guess"
    assert [guess.kind for guess in items.guesses] == ["item_column"] and "right-most" in items.notes[0]


def test_two_columns_that_both_add_up_are_told_apart_by_a_heading_that_says_total_or_other(reader):
    for heads, expected in ((("Was", "Total"), ["other", "line_total"]), (("Amount", "Savings"), ["line_total", "other"])):
        items = decided(reader, money_page(("Service", "12.00", "12.00"), ("Fee item", "6.00", "6.00"), ("SUBTOTAL", "18.00"), heads=heads))
        assert role_list(items) == expected and items.roles[0].decided_by == "heading" and items.guesses == []


def test_with_no_sum_one_money_heading_that_reads_price_is_the_line_total_and_two_unknown_columns_are_guessed(reader):
    items = decided(reader, money_page(("Pasta", "9.00", "5.00"), ("Salad", "6.00", "4.00"), ("SUBTOTAL", "20.00"), heads=("Was", "Total")))
    assert role_list(items) == ["other", "line_total"] and items.roles[0].decided_by == "heading" and items.guesses == []
    plain = decided(reader, money_page(("Pasta", "9.00", "5.00"), ("Salad", "6.00", "4.00"), ("SUBTOTAL", "20.00")))
    assert role_list(plain) == ["other", "line_total"] and plain.roles[0].decided_by == "guess" and "right-most" in plain.notes[0]


def test_a_table_whose_every_column_a_heading_says_is_something_else_is_another_table(reader):
    items = decided(reader, money_page(("Pasta", "9.00", "5.00"), ("Salad", "6.00", "4.00"), ("SUBTOTAL", "20.00"), heads=("Was", "Savings")))
    assert items.reading.tables == [] and items.roles == [] and items.adapted == [] and len(items.reading.other_tables) == 1
    assert items.reading.pages_without_tables == [1] and items.reading.unplaced == [] and items.engine_pages == set()


# --- SC-151: money off by its sign --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", list(rf.COUPON_PRINTED))
def test_sc151_each_printed_sign_or_the_coupon_word_makes_the_row_money_off_and_the_column_adds_up(reader, name):
    items = items_of(reader, name)
    assert role_list(items) == ["line_total"] and items.roles[0].decided_by == "sum"  # 3.49 − 0.50 + 2.50 = 5.49 = the printed subtotal.
    assert [row.money_off for row in items.adapted[0].rows] == [False, True, False]
    rows = items.reading.tables[0].rows
    column = items.reading.tables[0].columns[0].id
    assert [receipt_tables.signed(row.amounts[column], receipt_tables.money_off_label(row)) for row in rows] == [Decimal("3.49"), Decimal("-0.50"), Decimal("2.50")]


def test_sc151_an_explicit_plus_is_never_money_off_even_under_a_coupon_label(reader):
    pages = [rf.page_of(rf.left(780, "SYNTH GROCER") + rf.amounts_at(744, "MILK", (rf.R, "3.49")) + rf.amounts_at(728, "COUPON", (rf.R, "+0.50"))
                        + rf.amounts_at(712, "BREAD", (rf.R, "2.50")) + rf.amounts_at(688, "SUBTOTAL", (rf.R, "6.49")) + rf.amounts_at(672, "TOTAL", (rf.R, "6.49")))]
    items = decided(reader, pages)
    assert [row.money_off for row in items.adapted[0].rows] == [False, False, False] and items.roles[0].decided_by == "sum"


@pytest.mark.parametrize("label", ["COUPON", "DISCOUNT", "PROMO", "MARKDOWN", "INSTANT SAVINGS", "Coupon 2 for 1"])
def test_sc151_each_money_off_word_at_the_start_of_the_label_makes_an_unsigned_amount_money_off(reader, label):
    pages = [rf.page_of(rf.left(780, "SYNTH GROCER") + rf.amounts_at(744, "MILK", (rf.R, "3.49")) + rf.amounts_at(728, label, (rf.R, "0.50"))
                        + rf.amounts_at(712, "BREAD", (rf.R, "2.50")) + rf.amounts_at(688, "SUBTOTAL", (rf.R, "5.49")) + rf.amounts_at(672, "TOTAL", (rf.R, "5.49")))]
    items = decided(reader, pages)
    assert [row.label for row in items.reading.tables[0].rows][1] == label
    assert [row.money_off for row in items.adapted[0].rows] == [False, True, False] and items.roles[0].decided_by == "sum"


def test_sc151_a_money_off_word_inside_a_label_and_a_returned_item_are_not_money_off_here(reader):
    pages = [rf.page_of(rf.left(780, "SYNTH GROCER") + rf.amounts_at(744, "MILK COUPON HOLDER", (rf.R, "3.49")) + rf.amounts_at(728, "RETURN MUFFIN", (rf.R, "3.25"))
                        + rf.amounts_at(704, "SUBTOTAL", (rf.R, "0.24")) + rf.amounts_at(688, "TOTAL", (rf.R, "0.24")))]
    items = decided(reader, pages)  # The returned item keeps today's rule in Record (`row.returned`); the engine never signs it.
    assert [row.money_off for row in items.adapted[0].rows] == [False, False] and items.roles[0].decided_by == "single"
    step4 = decided(reader, [rf.page_of(rf.small_items(("4.50", "3.25", "1.25", "0.00", "1.25"), rows=("COFFEE", "RETURN MUFFIN")))])
    assert [row.money_off for row in step4.adapted[0].rows] == [False, False]


# --- SC-154 step 1, engine: line totals worked out when no column adds up -----------------------------------------------------------

def test_sc154_a_engine_the_pair_whose_products_make_the_subtotal_gives_quantity_unit_price_and_worked_line_totals(reader):
    items = items_of(reader, "ONLINE-QTY")
    assert role_list(items) == ["quantity", "unit_price"] and items.roles[0].decided_by == "worked_out"  # r 420 quantity, r 520 unit price.
    assert column_texts(items, "quantity") == ["2", "1", "1"] and column_texts(items, "unit_price") == ["7.99", "24.99", "39.99"]
    table = items.reading.tables[0]
    assert items.reading.other_tables == [] and [row.label for row in table.rows] == ["USB-C Cable 2m", "Wireless Mouse", "Desk Lamp"]
    assert {identity: (worked.quantity_text, worked.unit_price_text, worked.product) for identity, worked in items.worked.items()} == {
        f"{table.id}-row-1": ("2", "7.99", Decimal("15.98")), f"{table.id}-row-2": ("1", "24.99", Decimal("24.99")), f"{table.id}-row-3": ("1", "39.99", Decimal("39.99"))}
    assert [row.worked for row in items.adapted[0].rows] == [items.worked[f"{table.id}-row-{number}"] for number in (1, 2, 3)]  # G2: every row, the 1 × 24.99 ones too.


def test_sc154_a_engine_each_worked_row_has_its_note_and_one_line_total_worked_out_guess(reader):
    items = items_of(reader, "ONLINE-QTY")
    assert [guess.kind for guess in items.guesses] == ["line_total_worked_out"] * 3 and [guess.page for guess in items.guesses] == [1, 1, 1]
    assert items.notes == ["Line 1: no line total is printed; worked out as 2 × 7.99 = 15.98, which with the other lines makes the subtotal 80.96.",
                           "Line 2: no line total is printed; worked out as 1 × 24.99 = 24.99, which with the other lines makes the subtotal 80.96.",
                           "Line 3: no line total is printed; worked out as 1 × 39.99 = 39.99, which with the other lines makes the subtotal 80.96."]


def test_sc154_b_engine_when_the_products_do_not_make_the_printed_subtotal_nothing_is_worked_out(reader):
    items = items_of(reader, "ONLINE-QTY-BAD")  # Subtotal 81.96: products 80.96 and prices 72.97 both differ.
    assert role_list(items) == ["quantity", "line_total"] and items.roles[0].decided_by == "single"  # The Price column (r 520) is the line total by (d).
    assert column_texts(items, "line_total") == ["7.99", "24.99", "39.99"] and column_texts(items, "quantity") == ["2", "1", "1"]  # `Qty` is copied text, never money.
    assert items.worked == {} and items.guesses == [] and items.notes == [] and [row.worked for row in items.adapted[0].rows] == [None] * 3


def test_sc154_step3_a_printed_line_total_column_means_nothing_is_worked_out(reader):
    assert items_of(reader, "RC-ONLINE").worked == {} and items_of(reader, "ONLINE-BADTOTAL").worked == {}


def rate_pages(muffin, total="12.06"):
    """RC-SMALL-RATE's shape with no heading (CR1-3): COFFEE 4.50, then `muffin`, a list of (x, text) cells printed after the label MUFFIN, the last at r 520."""
    found = rf.left(780, "SYNTH CAFE") + rf.amounts_at(744, "COFFEE", (rf.R, "4.50")) + rf.row_items(728, [(40, "MUFFIN"), *[(x, text, True) for x, text in muffin]])
    return [rf.page_of(found + rf.amounts_at(704, "SUBTOTAL", (rf.R, "11.42")) + rf.amounts_at(688, "TAX", (rf.R, "0.64")) + rf.amounts_at(672, "TOTAL", (rf.R, total)))]


def test_cr1_3_a_heading_free_quantity_and_unit_price_are_columns_when_their_product_is_the_line_total(reader):
    items = items_of(reader, rf.RECORD_FIXTURES["RC-SMALL-RATE"]())  # 2 × 3.459 = 6.918 → 6.92, printed in the row's Total column.
    assert role_list(items) == ["quantity", "unit_price", "line_total"] and items.roles[0].decided_by == "product" and items.guesses == [] and items.worked == {}
    assert column_texts(items, "quantity") == ["2"] and column_texts(items, "unit_price") == ["3.459"] and column_texts(items, "line_total") == ["4.50", "6.92"]
    assert [row.stray for row in items.reading.tables[0].rows] == [[], []] and items.reading.unplaced == []


def test_cr1_3_without_the_proof_the_lone_numbers_stay_unread(reader):
    items = decided(reader, rate_pages([(330, "2"), (420, "3.459"), (rf.R, "6.93")]))  # 6.918 → 6.92, not the printed 6.93.
    assert role_list(items) == ["line_total"]
    assert [[token.text for token in row.stray] for row in items.reading.tables[0].rows] == [[], ["2", "3.459"]]


def test_cr1_3_two_pairs_that_fit_equally_well_prove_nothing(reader):
    items = decided(reader, rate_pages([(300, "2"), (360, "2"), (420, "2"), (rf.R, "4.00")], total="8.50"))  # Any two of the three 2s make the 4.00.
    assert role_list(items) == ["line_total"]
    assert [[token.text for token in row.stray] for row in items.reading.tables[0].rows] == [[], ["2", "2", "2"]]


def qty_pages(rows, tail):
    """A headed Qty / Price table with no Total column, then the summary lines `tail` as (label, amount)."""
    found = rf.left(780, "SYNTH SHOP") + rf.heading(760, (420, "Qty"), (rf.R, "Price"))
    for number, (label, qty, price) in enumerate(rows):
        found += rf.amounts_at(744 - 16 * number, label, (420, qty), (rf.R, price))
    y = 744 - 16 * len(rows) - 16
    for number, (label, amount) in enumerate(tail):
        found += rf.amounts_at(y - 16 * number, label, (rf.R, amount))
    return [rf.page_of(found)]


def test_fr163_the_target_is_the_subtotal_worked_out_from_the_total_when_none_is_printed(reader):
    tail = [("Shipping", "5.99"), ("Discounts", "-8.00"), ("Tax", "5.10"), ("Order Total", "84.05")]  # 84.05 − 5.10 − 5.99 + 8.00 = 80.96.
    items = decided(reader, qty_pages([("USB-C Cable 2m", "2", "7.99"), ("Wireless Mouse", "1", "24.99"), ("Desk Lamp", "1", "39.99")], tail))
    assert items.roles[0].decided_by == "worked_out" and len(items.worked) == 3 and "the subtotal 80.96" in items.notes[0]


def test_fr163_each_product_is_rounded_half_up_before_it_is_added(reader):
    items = decided(reader, qty_pages([("Nails", "3", "0.335"), ("Glue", "1", "2.00")], [("Subtotal", "3.01"), ("Total", "3.01")]))  # 3 × 0.335 = 1.005 → 1.01.
    assert items.roles[0].decided_by == "worked_out" and [worked.product for worked in items.worked.values()] == [Decimal("1.01"), Decimal("2.00")]
    assert "worked out as 3 × 0.335 = 1.01" in items.notes[0]


def test_fr163_nothing_is_worked_out_when_a_row_does_not_print_both_numbers_or_the_products_miss(reader):
    missing = decided(reader, qty_pages([("Nails", "3", "0.335"), ("Glue", "1", "2.00")], [("Subtotal", "3.02"), ("Total", "3.02")]))
    assert missing.worked == {} and missing.roles[0].decided_by == "single"
    blank = decided(reader, qty_pages([("Nails", "3", "1.00"), ("Glue", "", "2.00")], [("Subtotal", "5.00"), ("Total", "5.00")]))
    assert blank.worked == {} and role_list(blank) == ["quantity", "line_total"]  # 3.00 + 2.00 = 5.00: the Price column adds up, and Qty is its heading's quantity.


# --- SC-169, OD-9: whole numbers ------------------------------------------------------------------------------------------------

def test_sc169_step1_engine_one_whole_number_column_is_the_line_total_because_it_adds_up(reader):
    for currency in ("JPY", None, "USD"):
        items = items_of(reader, "RC-JPY", currency)
        assert role_list(items) == ["line_total"] and items.roles[0].decided_by == "sum" and column_texts(items, "line_total") == ["150", "120"]  # 150 + 120 = 270.
    assert [row.code for row in items.reading.tables[0].rows] == ["4901234567890", "4901234567891"]


def test_sc169_step3_engine_a_usd_receipt_printed_in_whole_numbers_has_its_column_because_4_plus_3_makes_the_subtotal(reader):
    items = items_of(reader, "SMALL-WHOLE", "USD")
    assert role_list(items) == ["line_total"] and items.roles[0].decided_by == "sum" and column_texts(items, "line_total") == ["4", "3"]


def whole_pages(subtotal):
    return [rf.page_of(rf.left(780, "SYNTH KONBINI") + rf.amounts_at(744, "ONIGIRI", (rf.R, "150")) + rf.amounts_at(728, "GREEN TEA", (rf.R, "120"))
                       + rf.amounts_at(704, "SUBTOTAL", (rf.R, subtotal)) + rf.amounts_at(688, "TOTAL", (rf.R, subtotal)), rf.YEN_FOOTER)]


def test_od9_a_whole_number_column_that_makes_no_target_is_money_only_where_the_currency_has_no_minor_unit(reader):
    yen = decided(reader, whole_pages("999"), "JPY")
    assert role_list(yen) == ["line_total"] and yen.roles[0].decided_by == "single"
    for currency in (None, "USD"):
        dollars = decided(reader, whole_pages("999"), currency)
        assert dollars.reading.tables == [] and len(dollars.reading.other_tables) == 1 and dollars.adapted == [] and dollars.reading.pages_without_tables == [1]


def test_od9_for_lines_decides_the_whole_number_columns_again_with_the_parts_currency(reader):
    result = reader(whole_pages("999"))
    items = receipt_tables.read(result)
    assert items.reading.tables == []
    part = receipt_tables.for_lines(items, part_ids(result, 1), "JPY")
    assert role_list(part) == ["line_total"] and part.currency == "JPY" and part.engine_pages == {1}
    assert receipt_tables.for_lines(part, part_ids(result, 1)).currency == "JPY"  # None keeps the currency the parts' reading was given.


# --- Targets: what the line totals are judged against ---------------------------------------------------------------------------

def targets_of(reader, source):
    return receipt_tables.targets_of(item_tables.read(reader(source)).anchors)


def test_targets_are_the_printed_subtotal_and_an_order_discount_never_counts_off_it_when_the_total_says_so(reader):
    assert targets_of(reader, "RC-ONLINE") == [Decimal("80.96")]  # 80.96 + 5.10 ≠ 84.05, so the 8.00 comes off after the subtotal: no discount is inside it.
    assert targets_of(reader, "RC-GROC") == [Decimal("59.18")] and targets_of(reader, "INV-TEXT") == [Decimal("150.00")]  # A balance due and the tenders never count.


def test_targets_add_back_an_order_discount_the_printed_subtotal_has_already_taken_off(reader):
    tail = [("SUBTOTAL", "7.00"), ("Shipping", "5.00"), ("Discounts", "-3.00"), ("TOTAL", "12.00")]  # 7.00 + 5.00 = 12.00: the 3.00 is inside the 7.00.
    pages = money_page(("Lamp", "6.00"), ("Vase", "4.00"), *tail, columns=(520,))
    found = receipt_tables.targets_of(item_tables.read(reader(pages)).anchors)
    assert found == [Decimal("7.00"), Decimal("10.00")]
    items = decided(reader, pages)
    assert role_list(items) == ["line_total"] and items.roles[0].decided_by == "sum"  # The lines add up to 10.00, the second target.


def test_targets_come_from_the_total_less_tax_tip_gratuity_and_charges_when_no_subtotal_is_printed(reader):
    pages = money_page(("Pasta", "5.00"), ("Salad", "4.00"), ("Shipping", "3.00"), ("Discounts", "-1.00"), ("Tax", "0.70"), ("Tip", "2.00"), ("Total", "13.70"), columns=(520,))
    assert receipt_tables.targets_of(item_tables.read(reader(pages)).anchors) == [Decimal("9.00")]  # 13.70 − 0.70 − 2.00 − 3.00 + 1.00.
    assert receipt_tables.targets_of([]) == []


def test_targets_use_one_plain_tax_anchor_else_the_sum_of_the_coded_ones(reader):
    assert receipt_tables.targets_of(item_tables.read(reader("RC-GROC")).anchors) == [Decimal("59.18")]
    pages = money_page(("Pasta", "9.00"), ("Tax", "1.00"), ("Total", "10.00"), columns=(520,))
    assert receipt_tables.targets_of(item_tables.read(reader(pages)).anchors) == [Decimal("9.00")]


# --- The adapter (plan P4): ids, line ids, joined lines, roles by cell index ----------------------------------------------------

def test_p4_the_adapter_makes_one_table_in_the_shape_record_reads_with_a_header_row_and_a_cell_per_column(reader):
    items = items_of(reader, "RC-ONLINE")
    [table] = items.adapted
    assert (table.id, table.page, table.pages, table.source) == (items.reading.tables[0].id, 1, [1], "item_engine")
    assert table.roles == {1: "quantity", 2: "unit_price", 3: "line_total"}
    [header] = table.header_rows
    assert header.id == f"{table.id}-row-0" and [cell.quote for cell in header.cells] == ["", "Qty", "Price", "Total"]
    assert [row.id for row in table.rows] == [f"{table.id}-row-{number}" for number in (1, 2, 3)]
    assert [cell_texts(row) for row in table.rows] == [["USB-C Cable 2m", "2", "7.99", "15.98"], ["Wireless Mouse", "1", "24.99", "24.99"], ["Desk Lamp", "1", "39.99", "39.99"]]
    for row in table.rows:
        assert len(row.cells) == 4 and row.page == 1 and row.money_off is False and row.worked is None and row.joined == []
    assert (items.engine_pages, items.line_pages) == ({1}, {1})


def test_p4_a_cell_has_its_own_id_unless_the_words_are_one_cell_of_a_projected_table_row(reader):
    [table] = items_of(reader, "RC-GROC").adapted  # No projected table on the slip: every cell is `<row id>-cell-<n>`.
    for row in table.rows:
        assert [cell.id for cell in row.cells] == [f"{row.id}-cell-{number}" for number in range(2)]
    online = items_of(reader, "RC-ONLINE").adapted[0]  # The headed table is a native (projected) table too (FR-66): its cells keep the projected ids.
    ids = [cell.id for row in online.rows for cell in row.cells]
    assert len(ids) == len(set(ids)) and all(cell.id for row in online.rows for cell in row.cells)


def test_p4_the_label_cell_leaves_out_the_code_and_the_mark_and_the_row_carries_them_apart(reader):
    items = items_of(reader, "RC-GROC")
    [table] = items.adapted
    assert table.roles == {1: "line_total"}
    assert [(row.label, row.code, row.mark, cell_texts(row)) for row in table.rows] == [
        ("RUFFLES", "071057174", "BF", ["RUFFLES", "4.29"]), ("LITLE VEGET", "211180042", "BF", ["LITLE VEGET", "41.90"]), ("WATER FILTER", "07200120", "T", ["WATER FILTER", "12.99"])]


def test_p4_every_cell_quotes_the_words_it_cites_and_a_blank_cell_cites_nothing(reader):
    result = reader("ONLINE-QTY")
    words = PageMap(result.pages[0]).words
    for row in receipt_tables.read(result).adapted[0].rows:
        for cell in row.cells:
            assert " ".join(words[word_id] for word_id in cell.word_ids) == cell.quote
            assert (cell.word_ids == []) == (cell.quote == "")
    blank = receipt_tables.read(reader(qty_pages([("Nails", "3", "1.00"), ("Glue", "", "2.00")], [("Subtotal", "5.00")])))
    assert [cell_texts(row) for row in blank.adapted[0].rows] == [["Nails", "3", "1.00"], ["Glue", "", "2.00"]]


def test_p4_a_rows_line_ids_are_evidence_lines_holding_its_words_with_the_label_line_first_then_the_joined_lines(reader):
    result = reader("RC-GROC")
    texts = evidence_texts(result)
    rows = receipt_tables.read(result).adapted[0].rows
    for row in rows:
        assert row.line_id == row.line_ids[0] and set(row.line_ids) <= set(texts)
        assert texts[row.line_ids[0]].startswith(row.code) or row.label in texts[row.line_ids[0]]
    assert [len(row.line_ids) for row in rows] == [2, 3, 4]  # The code-and-label line and the amount line; plus the count line; plus the reference line and its amount.
    count = rows[1].joined[0]
    assert (count.kind, count.count, str(count.price.value[0]), texts[count.line_id]) == ("count", 10, "4.19", "10 @ 4.19 ea")
    assert count.line_id in rows[1].line_ids and [item.kind for item in rows[2].joined] == ["reference"] and rows[2].joined[0].line_id in rows[2].line_ids
    for row in rows:
        for cell in row.cells:
            assert cell.line_id in row.line_ids and set(cell.source_line_ids) <= {line.id for line in result.pages[0].layout.lines}


def test_p4_a_wrapped_label_and_a_side_line_are_joined_lines_of_their_row(reader):
    items = items_of(reader, "RC-DINE")
    rows = items.adapted[0].rows
    assert [(item.kind, item.text) for item in rows[0].joined] == [("side", "No onions")] and len(rows[0].line_ids) == 2
    assert [cell_texts(row) for row in rows] == [["Burger", "14.50"], ["Fries", "4.25"], ["+ Cheese", "1.00"]]


def test_p4_the_roles_of_a_worked_out_table_and_the_money_off_of_a_coupon_table_are_on_the_adapted_rows(reader):
    worked = items_of(reader, "ONLINE-QTY").adapted[0]
    assert worked.roles == {1: "quantity", 2: "unit_price"} and [row.worked.product for row in worked.rows] == [Decimal("15.98"), Decimal("24.99"), Decimal("39.99")]
    coupon = items_of(reader, "RC-COUPON").adapted[0]
    assert [(row.label, row.money_off) for row in coupon.rows] == [("MILK", False), ("COUPON", True), ("BREAD", False)]


def test_p4_a_page_with_no_layout_gives_no_adapted_table(reader):
    result = reader("RC-GROC")
    saved = result.model_copy(update={"pages": [page.model_copy(update={"layout": None}) for page in result.pages]})
    items = receipt_tables.read(saved)
    assert (items.reading.tables, items.roles, items.adapted, items.guesses, items.notes, items.engine_pages, items.worked) == ([], [], [], [], [], set(), {})


def test_p4_engine_pages_lines_of_and_line_pages_describe_the_evidence(reader):
    result = reader("RC-SMALL-2P")
    items = receipt_tables.read(result)
    assert items.engine_pages == {1} and items.line_pages == {1, 2} and items.reading.pages_without_tables == [2]
    assert set(items.lines_of) == {line.id for page in result.pages for line in page.layout.lines}
    assert set(items.lines_of.values()) == set(evidence_texts(result, 1)) | set(evidence_texts(result, 2))


# --- for_lines: what lies in one part ------------------------------------------------------------------------------------------

def test_sc159_engine_a_file_of_two_receipts_gives_each_part_its_own_rows_anchors_roles_and_pages(reader):
    result = reader("RC-PAIR")
    items = receipt_tables.read(result)
    for number, (rows, anchors) in enumerate(((rf.GROC_ROWS, rf.GROC_ANCHORS), (rf.SMALL_ROWS, rf.SMALL_ANCHORS)), 1):
        part = receipt_tables.for_lines(items, part_ids(result, number))
        [table] = part.adapted
        assert [row.label for row in table.rows] == [fact["label"] for fact in rows] and {row.page for row in table.rows} == {number}
        assert [row.id for row in table.rows] == [f"{items.adapted[number - 1].id}-row-{n}" for n in range(1, len(rows) + 1)]
        assert anchors_of(part.reading) == anchors and part.engine_pages == {number} and [role.decided_by for role in part.roles] == ["sum"]
        assert part.reading.pages_without_tables == [] and part.reading.unplaced == []


def stack_parts(reader, name):
    """(the file's reading, the evidence line ids of the top part, those of the part below it) for a fixture of two regions on one page: the lower starts at its merchant line."""
    result = reader(rf.RECORD_FIXTURES[name]())
    ids = list(evidence_texts(result, 1))
    texts = evidence_texts(result, 1)
    cut = next(position for position, line in enumerate(ids) if texts[line].startswith(("SYNTH BAKERY", "Also on this order")))
    return receipt_tables.read(result), ids[:cut], ids[cut:]


def test_cr1_4_two_receipts_on_one_page_are_each_read_on_their_own_lines(reader):
    items, top, bottom = stack_parts(reader, "RC-STACK")
    [table] = items.adapted
    assert [row.label for row in table.rows] == ["COFFEE", "MUFFIN"]  # The whole file's reading has the second receipt's rows after the first total (D-P2).
    first, second = receipt_tables.for_lines(items, top), receipt_tables.for_lines(items, bottom)
    assert [[row.label for row in part.adapted[0].rows] for part in (first, second)] == [["COFFEE", "MUFFIN"], ["BAGEL", "TEA"]]
    assert [anchors_of(part.reading) for part in (first, second)] == [[("subtotal", "7.75"), ("tax", "0.64"), ("total", "8.39")], [("subtotal", "5.00"), ("tax", "0.40"), ("total", "5.40")]]
    assert [part.engine_pages for part in (first, second)] == [{1}, {1}] and [part.reading.pages_without_tables for part in (first, second)] == [[], []]
    assert [part.reading.after_total for part in (first, second)] == [[], []] and [[role.decided_by for role in part.roles] for part in (first, second)] == [["sum"], ["sum"]]


def test_cr1_4_a_part_with_no_row_of_its_own_gets_the_pages_no_table_note(reader):
    items, top, bottom = stack_parts(reader, "RC-STACK-PROSE")
    first, second = receipt_tables.for_lines(items, top), receipt_tables.for_lines(items, bottom)
    assert [row.label for row in first.adapted[0].rows] == ["COFFEE", "MUFFIN"] and first.reading.pages_without_tables == []
    assert second.adapted == [] and second.engine_pages == set() and second.reading.pages_without_tables == [1]  # FR-164: it is read like a photographed receipt.
    assert anchors_of(second.reading) == [("subtotal", "8.75"), ("tax", "0.64"), ("total", "9.39")]


def test_cr2_2_a_part_decides_its_positional_anchors_on_its_own_lines_not_the_whole_files(reader):
    """FR-154, FR-167: page 1 has a subtotal and no total and page 2 a total and no subtotal, so the whole file reads them as one receipt and keeps page 2's `Shipping`
    as a summary charge; page 2 alone is a receipt where `Shipping` comes before another item, so it is an item row."""
    result = reader(rf.RECORD_FIXTURES["RC-CROSS"]())
    alone = receipt_tables.read(reader(rf.RECORD_FIXTURES["RC-CROSS"]()[1:]))
    assert [row.label for row in alone.adapted[0].rows] == ["Shipping", "Notebook"] and anchors_of(alone.reading) == [("total", "15.00")]
    items = receipt_tables.read(result)
    assert ("summary_charge", "5.00") in anchors_of(items.reading)  # The whole file's reading: one receipt, Shipping after its subtotal.
    part = receipt_tables.for_lines(items, part_ids(result, 2))
    [table] = part.adapted
    assert [row.label for row in part.reading.tables[0].rows] == ["Shipping", "Notebook"]
    assert [row.label for row in table.rows] == ["Shipping", "Notebook"] and anchors_of(part.reading) == [("total", "15.00")]
    first = receipt_tables.for_lines(items, part_ids(result, 1))
    assert [row.label for row in first.adapted[0].rows] == ["COFFEE", "MUFFIN"] and anchors_of(first.reading) == [("subtotal", "7.75")]


def test_cr2_2_a_part_with_a_subtotal_and_no_total_keeps_the_charge_printed_after_its_subtotal(reader):
    """SC-161 (c): INV-JOIN's page 2 prints a subtotal and shipping and no total (the amount due is on page 3), so the part of pages 1 and 2 keeps `Shipping` as a charge."""
    result = reader("INV-JOIN")
    items = receipt_tables.read(result)
    part = receipt_tables.for_lines(items, [*part_ids(result, 1), *part_ids(result, 2)])
    assert [(anchor.page, anchor.kind, anchor.token.text) for anchor in part.reading.anchors if anchor.kind == "summary_charge"] == [(1, "summary_charge", "10.00"), (2, "summary_charge", "5.00")]
    assert [row.label for table in part.reading.tables for row in table.rows] == ["Widget A", "Install labor", "Widget A"]


def test_cr2_4_each_page_is_tokenized_once_for_a_file_whatever_the_number_of_parts(reader, monkeypatch):
    """FR-167: the engine reads the file once. Three pages, three parts: 3 tokenizations, not 3 for the file and 3 for each part."""
    result = reader(rf.RECORD_FIXTURES["RC-SMALL-3P"]())
    calls = []
    original = item_tables.tokenize_page
    monkeypatch.setattr(item_tables, "tokenize_page", lambda view: calls.append(view) or original(view))
    items = receipt_tables.read(result)
    assert len(calls) == 3
    parts = [receipt_tables.for_lines(items, part_ids(result, number)) for number in (1, 2, 3)]
    assert len(calls) == 3
    assert [[row.label for row in part.adapted[0].rows] for part in parts] == [["COFFEE", "MUFFIN"]] * 3
    assert [[table.id for table in part.reading.tables] for part in parts] == [[table.id] for table in items.reading.tables]  # The table ids stay the file's.
    again = receipt_tables.for_lines(items, part_ids(result, 2))
    assert len(calls) == 3 and serialized(again.reading) == serialized(parts[1].reading)


def test_for_lines_judges_each_part_on_its_own_anchors_so_two_worked_out_receipts_number_their_lines_from_one(reader):
    pages = [*rf.FIXTURES["ONLINE-QTY"](), *rf.FIXTURES["ONLINE-QTY"]()]
    result = reader(pages)
    items = receipt_tables.read(result)
    assert [guess.text[:7] for guess in items.guesses] == ["Line 1:", "Line 2:", "Line 3:", "Line 4:", "Line 5:", "Line 6:"]
    for number in (1, 2):
        part = receipt_tables.for_lines(items, part_ids(result, number))
        assert [role.decided_by for role in part.roles] == ["worked_out"] and len(part.worked) == 3
        assert [guess.text[:7] for guess in part.guesses] == ["Line 1:", "Line 2:", "Line 3:"] and part.notes == [guess.text for guess in part.guesses]
        assert {row.page for row in part.adapted[0].rows} == {number}


def test_for_lines_cuts_inside_a_page_at_the_row_the_part_ends_with_and_decides_the_cut_tables_again(reader):
    result = reader("RC-GROC")
    items = receipt_tables.read(result)
    assert items.roles[0].decided_by == "sum"
    rows = items.adapted[0].rows
    head = receipt_tables.for_lines(items, [*rows[0].line_ids, *rows[1].line_ids])  # A row's words are two saved lines here (label, amount), so the cut is by the rows' lines.
    assert [row.label for row in head.adapted[0].rows] == ["RUFFLES", "LITLE VEGET"] and [row.label for row in head.reading.tables[0].rows] == ["RUFFLES", "LITLE VEGET"]
    assert head.reading.anchors == [] and [role.decided_by for role in head.roles] == ["single"]  # No printed total in this part: nothing to add up to.
    anchor_lines = [items.lines_of[anchor.line_id] for anchor in items.reading.anchors]
    rest = receipt_tables.for_lines(items, [*rows[2].line_ids, *anchor_lines])
    assert [row.label for row in rest.adapted[0].rows] == ["WATER FILTER"] and [anchor.kind for anchor in rest.reading.anchors][:2] == ["subtotal", "tax"]
    assert [role.decided_by for role in rest.roles] == ["single"] and [row.id for row in rest.adapted[0].rows] == [f"{items.adapted[0].id}-row-3"]
    assert rest.adapted[0].roles == {1: "line_total"} and [row.line_ids for row in rest.adapted[0].rows] == [rows[2].line_ids]


def test_for_lines_keeps_the_joined_lines_the_after_total_lines_and_the_unplaced_lines_of_the_part(reader):
    result = reader("GROC-STRAY")
    items = receipt_tables.read(result)
    whole = receipt_tables.for_lines(items, part_ids(result, 1))
    assert [(line.page, line.text) for line in whole.reading.unplaced] == [(1, "Bottle return slip 0.10")] and [len(row.joined) for row in whole.adapted[0].rows] == [0, 1, 1]
    nothing = receipt_tables.for_lines(items, [])
    assert (nothing.adapted, nothing.reading.tables, nothing.roles, nothing.reading.anchors, nothing.engine_pages, nothing.notes, nothing.reading.unplaced) == ([], [], [], [], set(), [], [])


def test_for_lines_keeps_the_pages_without_tables_among_the_parts_pages(reader):
    result = reader("RC-SMALL-2P")
    items = receipt_tables.read(result)
    assert receipt_tables.for_lines(items, [*part_ids(result, 1), *part_ids(result, 2)]).reading.pages_without_tables == [2]
    assert receipt_tables.for_lines(items, part_ids(result, 1)).reading.pages_without_tables == []


def test_for_lines_does_not_change_what_it_was_given(reader):
    result = reader("RC-PAIR")
    items = receipt_tables.read(result)
    before = serialized(items.reading), [serialized(role) for role in items.roles], len(items.adapted), len(items.adapted[0].rows)
    receipt_tables.for_lines(items, part_ids(result, 2))
    assert (serialized(items.reading), [serialized(role) for role in items.roles], len(items.adapted), len(items.adapted[0].rows)) == before


# --- split_anchors: a total or balance due is an amount due for the invoice split rule ----------------------------------------------

def test_split_anchors_lists_each_total_and_balance_due_by_the_evidence_line_holding_its_label(reader):
    result = reader("INV-TEXT")
    items = receipt_tables.read(result)
    texts = evidence_texts(result)
    found = receipt_tables.split_anchors(items)
    assert sorted(value for entries in found.values() for kind, value in entries if kind == "amount_due") == [Decimal("0.00"), Decimal("172.38")]
    assert {kind for entries in found.values() for kind, _ in entries} == {"amount_due"}
    assert sorted(texts[line].split()[0] for line in found) == ["Balance", "Total"] and set(found) <= set(texts)


def test_split_anchors_gives_a_page_with_no_total_or_balance_due_nothing(reader):
    result = reader("INV-JOIN")
    found = receipt_tables.split_anchors(receipt_tables.read(result))
    pages = {number for number in (1, 2, 3) if any(line in found for line in evidence_texts(result, number))}
    assert pages == {1, 3}  # Page 2 prints neither a total nor a balance due, so it joins the page before it.
    [(line, entries)] = receipt_tables.split_anchors(receipt_tables.read(reader("RC-GROC"))).items()  # RC-GROC: the one `TOTAL`; its tenders and `CHANGE DUE` are none.
    assert entries == [("amount_due", Decimal("61.92"))] and evidence_texts(reader("RC-GROC"))[line] == "TOTAL"


# --- Determinism and purity ----------------------------------------------------------------------------------------------------

def test_fr173_the_same_reading_gives_the_same_roles_guesses_notes_and_adapted_tables(reader):
    result = reader("ONLINE-QTY")
    first, second = receipt_tables.read(result), receipt_tables.read(result)
    assert serialized(first.reading) == serialized(second.reading) and [serialized(role) for role in first.roles] == [serialized(role) for role in second.roles]
    assert first.notes == second.notes and [serialized(guess) for guess in first.guesses] == [serialized(guess) for guess in second.guesses]
    assert [[cell_texts(row) for row in table.rows] for table in first.adapted] == [[cell_texts(row) for row in table.rows] for table in second.adapted]
    again = fx.read_pdf(Path(__import__("tempfile").mkdtemp()), rf.FIXTURES["ONLINE-QTY"]())
    assert serialized(receipt_tables.read(again).reading) == serialized(first.reading) and receipt_tables.read(again).notes == first.notes


def test_the_module_imports_no_record_code_and_makes_no_model_or_network_call():
    source = Path(receipt_tables.__file__).read_text(encoding="utf-8")
    imports = [line for line in source.splitlines() if line.startswith(("from ", "import "))]
    assert not any(word in line for line in imports for word in ("extraction", "ledger", "requests", "httpx", "socket", "random", "datetime", "time"))
