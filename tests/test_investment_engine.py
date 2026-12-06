"""The holding table reader, engine level (specs/pdf-table-engine-investments/test-contract.md), slice SL-01: P-checks, then the holding rows with their tokens, columns,
sections and joined lines (SC-170 step 2 and its variants (c) - (f), SC-171 step 1, SC-172 step 1), the summary anchors and their word lists (SC-170, SC-174 step 1, SC-176
step 1, SC-177 step 1), other tables (SC-179 step 4, the household page), unplaced lines, pages with no table, the account key lines (SC-182 step 5), FR-185's accounting
recounted from the saved words, and determinism. Which column is the quantity, price or value (FR-182), which candidate is the holdings table (FR-183), the summary
block's column (FR-184), cash printed apart (FR-187) and the account split are SL-02's.

`pcheck_*` say each synthetic fixture has the shape the contract intends when the real reader reads it; the others compare the reader's tables with the facts written out
by hand in tests/investment_engine_fixtures.py. A failed P-check is a fixture or reader problem, never a reason to change an expected value. No store and no model: every
test reads a saved reading of a synthetic PDF.
"""

from dataclasses import asdict
import json
from pathlib import Path
import random
import socket
import tempfile

import pytest

from home_manager.documents import holding_tables
from home_manager.documents.page_converters import shared_of
from home_manager.documents.table_engine import ALIGN, PageView
import investment_engine_fixtures as inf
import pdf_import_fixtures as fx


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
            pages = inf.FIXTURES[source]() if isinstance(source, str) else source
            result = fx.read_pdf(tmp_path_factory.mktemp("investment"), pages, **options)
            assert [page.method for page in result.pages] == ["embedded_text"] * len(pages)
            cache[key] = result
        return cache[key]

    return read


def engine_of(reader, source, **options):
    return holding_tables.read(reader(source), **options)


def amount_columns(table):
    return [column for column in table.columns if column.kind != "text"]


def facts(table):
    """A table's rows as the contract writes them: label, symbol and the printed text in each amount column left to right ("" where the row prints none)."""
    columns = [column.id for column in amount_columns(table)]
    return [(row.label, row.symbol, [row.cells[column].text if column in row.cells else "" for column in columns]) for row in table.rows]


def edges_of(result, table):
    """The right edges, in points, of a table's amount columns left to right (the saved boxes are in preview units)."""
    scale = fx.scale(result.pages[table.pages[0] - 1].layout)
    return [column.extent[1] / scale for column in amount_columns(table)]


def anchor_facts(reading, kinds=None):
    """Per anchor in reading order: its kind and the printed text of each of its tokens, left to right."""
    return [(anchor.kind, [token.text for token in sorted(anchor.tokens.values(), key=lambda token: token.box[0])]) for anchor in reading.anchors
            if kinds is None or anchor.kind in kinds]


def serialized(value):
    return json.dumps(asdict(value), sort_keys=True, default=str)  # Decimal is the only value json can't write.


def close(found, expected, slack=2.0):
    assert len(found) == len(expected), (found, expected)
    assert all(abs(one - two) <= slack for one, two in zip(found, expected)), (found, expected)


# === P-checks: the shape of each fixture ====================================================================================

NATIVE = [name for name in inf.FIXTURES if name not in inf.NOT_NATIVE]


@pytest.mark.parametrize("name", NATIVE)
def test_pcheck_every_page_is_native_text_and_the_reader_states_only_the_expected_layout_issues(reader, name):
    result = reader(name)
    for number, page in enumerate(result.pages, 1):
        assert fx.nonspace(page.layout.raw_text) >= fx.MINIMUM_FOOTER
        assert set(page.layout.issues) <= {"unresolved_columns"}, f"page {number}: {page.layout.issues}"


@pytest.mark.parametrize("name", [name for name in NATIVE if name != "IN-FLAT"])
def test_pcheck_each_amount_column_agrees_on_its_edge(reader, name):
    """The saved word boxes of each column agree on the edge it is aligned at within the reader's glyph slack (a word ending in the digit 1 ends about 1.6 pt short of its
    advance), so a fixture the engine can't read as a table is the fixture's fault."""
    result = reader(name)
    reading = holding_tables.read(result)
    for table in [*reading.tables, *reading.other_tables]:
        for column in amount_columns(table):
            if column.align != "right":
                continue
            scale = fx.scale(result.pages[table.pages[0] - 1].layout)
            # A row with a footnote mark prints it after the amount, so the amount's own box ends the mark's width short of the column edge.
            edges = [row.cells[column.id].box[2] / scale for row in table.rows if column.id in row.cells and not getattr(row, "marks", None)]
            assert not edges or max(edges) - min(edges) <= 2.0, (name, table.id, column.id, edges)


def test_pcheck_the_flat_statement_has_unaligned_amounts(reader):
    """IN-FLAT's three dollar amounts' right edges differ pairwise by more than the engine's column tolerance (0.75 of a 10 pt font)."""
    result = reader("IN-FLAT")
    view = PageView(shared_of(result.pages[0]))
    scale = fx.scale(result.pages[0].layout)
    edges = [view.box[word.id][2] / scale for row in view.rows for word in row if word.text.startswith("$")]
    assert len(edges) == 3
    assert all(abs(one - two) > ALIGN * 10 for index, one in enumerate(edges) for two in edges[index + 1:]), edges


def test_pcheck_the_scanned_fixture_is_a_page_with_no_text():
    assert inf.FIXTURES["SCAN-BROK"]() == [None]


# === SC-170 step 2: IN-BROK ==================================================================================================

def test_sc170_step2_in_brok_reads_one_table_with_four_rows_five_amount_columns_and_a_symbol_column(reader):
    result = reader("IN-BROK")
    reading = engine_of(reader, "IN-BROK")
    [table] = reading.tables
    assert table.pages == [1] and table.kind is None and table.title is None and table.sections == []
    assert [column.kind for column in table.columns] == ["text", "amount", "amount", "amount", "amount", "amount"]
    assert table.symbol_column == table.columns[0].id and table.columns[0].labels == ["Symbol"]
    assert [column.labels for column in amount_columns(table)] == [["Quantity"], ["Price"], ["Market Value"], ["Cost Basis"], ["Gain/Loss"]]
    close(edges_of(result, table), inf.BROK_EDGES)
    assert facts(table) == inf.BROK_ROWS
    assert [row.symbol_word_ids != [] for row in table.rows] == [True, True, True, False]
    assert reading.other_tables == [] and reading.unplaced == [] and reading.pages_without_tables == [] and reading.preamble_pages == []
    assert [row.cash_word for row in table.rows] == [False, False, False, True]  # `Cash & Sweep`, inside the table, is a row and never a cash anchor.
    assert not any(anchor.kind == "cash" for anchor in reading.anchors)


def test_sc170_step2_the_percentage_column_is_never_money_and_tickers_are_label_text(reader):
    reading = engine_of(reader, "IN-BROK")
    [table] = reading.tables
    texts = {token.text for row in table.rows for token in row.cells.values()}
    assert not any(text.endswith("%") for text in texts)
    assert all(row.stray == [] for row in table.rows)
    for row in table.rows[:3]:  # The symbol is the symbol column's cell, not an amount and not in the label.
        assert row.symbol in ("SYMX", "SYBX", "SYGC") and row.symbol not in row.label


def test_sc170_step2_the_anchors_are_the_summary_block_and_the_ending_value_twice(reader):
    reading = engine_of(reader, "IN-BROK")
    assert anchor_facts(reading) == inf.BROK_ANCHORS
    assert [anchor.direction for anchor in reading.anchors if anchor.kind == "flow"] == inf.BROK_DIRECTIONS
    assert [anchor.order for anchor in reading.anchors] == list(range(8))
    [table] = reading.tables
    assert table.total is reading.anchors[7] and reading.anchors[7].label == "total account value"
    [block] = reading.blocks
    assert len(block.anchors) == 7 and [anchor.kind for anchor in block.anchors] == [kind for kind, _ in inf.BROK_ANCHORS[:7]]
    assert [block.heads[column] for column in block.columns] == [["This Period"], ["Year to Date"]]


def test_sc170_step2_no_anchor_is_a_row_and_each_anchor_lies_on_its_own_line(reader):
    result = reader("IN-BROK")
    reading = holding_tables.read(result)
    [table] = reading.tables
    row_lines = {line for row in table.rows for line in row.line_ids}
    assert not row_lines & {anchor.line_id for anchor in reading.anchors}
    words = {word.id: word.text for word in result.pages[0].layout.words}
    last = reading.anchors[-1]
    assert [words[word_id] for word_id in last.word_ids] == ["Total", "Account", "Value", "18,000.00"]
    assert [words[token.word_ids[0]] for token in last.tokens.values()] == ["18,000.00"]
    # The anchor under the table prints in the table's own value column.
    assert list(last.tokens) == [table.columns[3].id]


def test_sc170_c_a_unit_cost_column_is_a_column_of_its_own(reader):
    """The right edges are IN-BROK-UNIT's (a positions-only deviation from the contract, see `unit_pages`): r 265 / 312 / 380 / 430 / 488 / 543."""
    result = reader("IN-BROK-UNIT")
    reading = engine_of(reader, "IN-BROK-UNIT")
    [table] = reading.tables
    close(edges_of(result, table), [265, 312, 380, 430, 488, 543])
    assert [column.labels for column in amount_columns(table)] == [["Quantity"], ["Price"], ["Market Value"], ["Unit Cost"], ["Cost Basis"], ["Gain/Loss"]]
    assert [row[2] for row in facts(table)] == [["40", "250.00", "10,000.00", "200.00", "8,000.00", "2,000.00"], ["152.347", "23.4567", "3,573.56", "23.63", "3,600.00", "-26.44"],
                                              ["25", "120.10", "3,002.50", "100.00", "2,500.00", "502.50"], ["", "", "1,423.94", "", "", ""]]
    assert reading.unplaced == [] and reading.other_tables == [] and anchor_facts(reading, ("beginning_value", "ending_value"))[0] == ("beginning_value", ["17,400.00", "15,000.00"])


def test_sc170_d_without_a_gain_column_or_a_heading_the_cost_column_is_still_a_column(reader):
    result = reader("IN-BROK-NOGAIN")
    [table] = engine_of(reader, "IN-BROK-NOGAIN").tables
    assert [column.labels for column in table.columns] == [[]] * len(table.columns) and table.headings == []
    close(edges_of(result, table), [270, 330, 400, 460])
    assert [row[2] for row in facts(table)][1] == ["152.347", "23.4567", "3,573.56", "3,600.00"]


def test_sc170_e_a_line_whose_amount_sits_outside_every_column_is_unplaced(reader):
    reading = engine_of(reader, "IN-BROK-STRAY")
    [table] = reading.tables
    assert facts(table) == inf.BROK_ROWS and anchor_facts(reading) == inf.BROK_ANCHORS
    assert [(item.page, item.text) for item in reading.unplaced] == [(1, "Pending settlement 250.00")]


def test_sc170_f_the_content_stream_order_changes_nothing(reader):
    shuffled = [dict(page, items=random.Random(17).sample(page["items"], len(page["items"]))) for page in inf.FIXTURES["IN-BROK"]()]
    assert shuffled[0]["items"] != inf.FIXTURES["IN-BROK"]()[0]["items"]
    reading = holding_tables.read(reader(shuffled))
    [table] = reading.tables
    assert facts(table) == inf.BROK_ROWS and anchor_facts(reading) == inf.BROK_ANCHORS
    assert reading.unplaced == [] and reading.pages_without_tables == [] and reading.other_tables == []


def test_fr178_a_footnote_mark_joined_to_an_amount_is_not_part_of_it_and_stays_on_the_row(reader):
    [table] = engine_of(reader, "IN-BROK-NOTES").tables
    assert facts(table) == inf.BROK_ROWS  # `10,000.00*` and `1,423.94*` read as the amounts.
    assert [row.marks for row in table.rows] == [["*"], [], [], ["*"]]


# === SC-171 step 1: columns by alignment, headings never required ===========================================================

def test_sc171_step1_a_known_headings_unknown_headings_and_none_give_the_same_columns(reader):
    known = engine_of(reader, "IN-BROK").tables[0]
    odd = engine_of(reader, "IN-BROK-ODD")
    [odd_table] = odd.tables
    assert facts(odd_table) == inf.BROK_ROWS and [column.labels for column in amount_columns(odd_table)] == [["Units"], ["Each"], ["Worth"], ["Paid"], ["Change"]]
    assert odd_table.columns[0].labels == ["Ticker"] and anchor_facts(odd) == inf.BROK_ANCHORS
    assert [column.kind for column in odd_table.columns] == [column.kind for column in known.columns]  # (`align` of a column of equal-width values is a toss-up.)
    assert [row.label for row in odd_table.rows] == [row.label for row in known.rows]


def test_sc171_step1_c_with_no_heading_and_price_and_quantity_swapped_the_columns_are_the_same_places(reader):
    result = reader("IN-BROK-NOHEAD")
    reading = engine_of(reader, "IN-BROK-NOHEAD")
    [table] = reading.tables
    assert table.headings == [] and all(column.labels == [] for column in table.columns)
    close(edges_of(result, table), inf.BROK_EDGES)
    assert [row[2] for row in facts(table)][:2] == [["250.00", "40", "10,000.00", "8,000.00", "2,000.00"], ["23.4567", "152.347", "3,573.56", "3,600.00", "-26.44"]]
    assert reading.unplaced == []


@pytest.mark.parametrize("name", ["IN-BROK-2P-HEAD", "IN-BROK-2P-NOHEAD"])
def test_sc171_step1_d_a_table_continued_on_the_next_page_keeps_its_columns_with_or_without_the_heading(reader, name):
    result = reader(name)
    reading = engine_of(reader, name)
    [table] = reading.tables
    assert table.pages == [1, 2]
    close(edges_of(result, table), inf.BROK_EDGES)
    assert facts(table) == inf.BROK_ROWS
    assert [row.page for row in table.rows] == [1, 1, 2, 2]
    assert all(row.stray == [] for row in table.rows) and reading.unplaced == []
    assert anchor_facts(reading) == [*inf.BROK_ANCHORS[:7], ("ending_value", ["18,000.00"])] and reading.anchors[7].page == 2
    assert reading.anchors[7].tokens.keys() == {table.columns[3].id}  # The closing anchor on page 2 prints in the value column of page 1's table.
    assert [column.labels for column in amount_columns(table)][0] == ["Quantity"]


def test_sc171_step1_e_two_columns_that_both_add_up_are_two_columns(reader):
    result = reader("IN-TWIN")
    reading = engine_of(reader, "IN-TWIN")
    [table] = reading.tables
    close(edges_of(result, table), [400, 520])
    assert facts(table) == [("SYNTH FUND A", None, ["5,100.00", "5,000.00"]), ("SYNTH FUND B", None, ["1,900.00", "2,000.00"])]
    assert anchor_facts(reading) == [("ending_value", ["7,000.00"])] and list(reading.anchors[0].tokens) == [table.columns[1].id]


# === SC-172 step 1: lines under a holding, sections and their totals =========================================================

def test_sc172_step1_sections_totals_and_a_wrapped_name_joined_to_its_row(reader):
    reading = engine_of(reader, "IN-BROK-WRAP")
    [table] = reading.tables
    assert [(section.title, section.total.kind, [token.text for token in section.total.tokens.values()], len(section.row_ids)) for section in table.sections[:2]] == [
        ("Equities", "section_total", ["13,002.50"], 2), ("Mutual Funds", "section_total", ["3,573.56"], 1)]
    assert [(section.title, section.total, len(section.row_ids)) for section in table.sections[2:]] == [("Cash & Equivalents", None, 1)]
    assert [row.section for row in table.rows] == ["Equities", "Equities", "Mutual Funds", "Cash & Equivalents"]
    assert [row.label for row in table.rows] == ["SYNTH TOTAL MARKET ETF", "SYNTH GROWTH CO", "SYNTH BOND INDEX FUND", "Cash & Sweep"]
    bond = table.rows[2]
    assert [(item.text, item.line_id in bond.line_ids) for item in bond.joined] == [("ADMIRAL SHARES", True)] and len(bond.line_ids) == 2
    assert bond.joined[0].line_id == bond.line_ids[1] and not any(row.joined for row in table.rows if row is not bond)
    assert [anchor.kind for anchor in reading.anchors if anchor.kind in ("section_total", "cash", "holdings_total")] == ["section_total", "section_total"]
    assert reading.unplaced == [] and reading.other_tables == [] and table.total.kind == "ending_value"


def test_sc172_step1_a_row_cites_the_words_of_its_own_line_and_each_joined_line(reader):
    result = reader("IN-BROK-WRAP")
    [table] = holding_tables.read(result).tables
    words = {word.id: word.text for word in result.pages[0].layout.words}
    bond = table.rows[2]
    assert [words[word_id] for word_id in bond.word_ids] == ["SYNTH", "BOND", "INDEX", "FUND", "SYBX", "152.347", "23.4567", "3,573.56", "3,600.00", "-26.44", "19.9%"]
    assert [words[word_id] for word_id in bond.symbol_word_ids] == ["SYBX"] and [words[word_id] for word_id in bond.label_word_ids] == ["SYNTH", "BOND", "INDEX", "FUND"]
    view = PageView(shared_of(result.pages[0]))
    assert bond.line_ids == list(dict.fromkeys([*view.lines(bond.word_ids), bond.joined[0].line_id]))


def test_sc172_b_a_section_total_that_is_not_its_sections_sum_is_still_a_section_total_anchor(reader):
    reading = engine_of(reader, "WRAP-BADSEC")
    [table] = reading.tables
    assert [(section.title, [token.text for token in section.total.tokens.values()]) for section in table.sections[:2]] == [("Equities", ["13,002.50"]), ("Mutual Funds", ["3,537.56"])]


# === SC-174 step 1: plan statements and a table that adds up but isn't the holdings =========================================

def test_sc174_step1_the_funds_table_and_balance_by_source_are_two_candidates_and_the_anchors_are_found(reader):
    result = reader("IN-401K")
    reading = engine_of(reader, "IN-401K")
    funds, source = reading.tables
    assert funds.kind is None and funds.title is None and source.kind == "balance_by_source" and source.title == "Balance by Source"
    assert [column.kind for column in funds.columns] == ["amount"] * 3 and [column.labels for column in funds.columns] == [["Units"], ["Unit Price"], ["Balance"]]
    close(edges_of(result, funds), [330, 400, 490])
    assert facts(funds) == inf.K401_ROWS and funds.symbol_column is None and all(row.symbol is None for row in funds.rows)
    assert facts(source) == [("Employee Deferral", None, ["9,000.00"]), ("Employer Match", None, ["5,494.19"])]
    assert anchor_facts(reading) == inf.K401_ANCHORS
    assert funds.total is reading.anchors[0] and source.total is reading.anchors[1]  # `Total` under a table closes it: the funds' is a holdings total, the titled run's another total.
    assert [anchor.kind for anchor in reading.anchors if anchor.kind == "ending_value"] == ["ending_value"] and reading.anchors[3].label == "ending balance"
    assert reading.unplaced == [] and reading.other_tables == []


def test_sc174_b_the_balance_by_source_block_printed_first_is_found_first_as_a_titled_run(reader):
    reading = engine_of(reader, "401K-SOURCE-FIRST")
    source, funds = reading.tables
    assert (source.kind, funds.kind) == ("balance_by_source", None) and facts(funds) == inf.K401_ROWS
    assert [kind for kind, _ in anchor_facts(reading)] == ["other_total", "holdings_total", "information", "ending_value"]


def test_sc174_c_a_funds_table_with_no_units_and_the_source_table_are_both_candidates(reader):
    reading = engine_of(reader, "401K-NOUNITS")
    funds, source = reading.tables
    assert len(funds.columns) == 1 and len(source.columns) == 1 and funds.kind is None and source.kind == "balance_by_source"
    assert facts(funds) == [("SYNTH 2050 TARGET FUND", None, ["12,494.19"]), ("SYNTH STABLE VALUE FUND", None, ["2,000.00"])]
    assert [column.labels for column in funds.columns] == [["Balance"]]


# === SC-176 step 1: label tokens (IN-BOND) and a table mixing shares and bonds ===============================================

def test_sc176_step1_the_rate_the_maturity_date_and_the_cusip_are_label_text_never_cells(reader):
    result = reader("IN-BOND")
    reading = engine_of(reader, "IN-BOND")
    [table] = reading.tables
    close(edges_of(result, table), [380, 440, 520])
    assert facts(table) == inf.BOND_ENGINE_ROWS and anchor_facts(reading) == inf.BOND_ANCHORS
    treasury = table.rows[0]
    assert all(text in treasury.label or text in table.rows[1].label for text in inf.LABEL_TEXT)
    assert not {token.text for row in table.rows for token in row.cells.values()} & set(inf.LABEL_TEXT)
    assert [anchor.kind for anchor in reading.anchors] == ["holdings_total", "accrued_interest", "ending_value"]
    assert reading.unplaced == [] and table.total is reading.anchors[0]


def test_sc176_d_a_joined_line_holds_the_rate_maturity_and_cusip_of_a_treasury_in_a_mixed_table(reader):
    reading = engine_of(reader, "BOND-MIXED")
    [table] = reading.tables
    assert [row.label for row in table.rows] == ["SYNTH TOTAL MARKET ETF", "SYNTH BOND INDEX FUND", "SYNTH GROWTH CO", "US TREASURY NOTE", "Cash & Sweep"]
    treasury = table.rows[3]
    assert treasury.symbol is None and [item.text for item in treasury.joined] == ["4.25% 08/15/2030 CUSIP 912828XY1"] and len(treasury.line_ids) == 2
    assert facts(table)[3][2] == ["10,000", "99.875", "9,987.50", "9,900.00", "87.50"]
    assert anchor_facts(reading)[-1] == ("ending_value", ["27,987.50"]) and reading.unplaced == []


# === SC-177 step 1: cash printed apart ======================================================================================

def test_sc177_step1_a_cash_line_below_the_holdings_total_is_a_cash_anchor_outside_the_table(reader):
    reading = engine_of(reader, "IN-BROK-CASH")
    [table] = reading.tables
    assert [row.label for row in table.rows] == ["SYNTH TOTAL MARKET ETF", "SYNTH BOND INDEX FUND", "SYNTH GROWTH CO"] and table.total.kind == "holdings_total"
    assert anchor_facts(reading)[7:] == [("holdings_total", ["16,576.06"]), ("cash", ["1,423.94"]), ("ending_value", ["18,000.00"])]
    assert reading.anchors[8].label == "cash and cash equivalents" and not any(row.cash_word for row in table.rows) and reading.unplaced == []


def test_sc177_b_c_cash_inside_the_table_is_a_row_and_a_cash_line_after_the_total_is_an_anchor(reader):
    reading = engine_of(reader, "IN-BROK-CASH-TWICE")
    [table] = reading.tables
    assert [row.label for row in table.rows][-1] == "Cash & Sweep" and table.rows[-1].cash_word
    assert anchor_facts(reading)[7:] == [("ending_value", ["18,000.00"]), ("cash", ["1,423.94"])]


def test_sc177_d_a_short_cash_line_is_the_same_kind_of_anchor(reader):
    reading = engine_of(reader, "IN-BROK-CASH-SHORT")
    assert anchor_facts(reading)[8] == ("cash", ["1,400.00"])


# === Other anchors, bad and odd statements (shapes later slices rely on) =====================================================

def test_the_summary_block_signs_columns_and_headings_are_all_found(reader):
    for name, heads in (("IN-BROK-SIGNS", ["This Period", "Year to Date"]), ("IN-BROK-YTDFIRST", ["Year to Date", "This Period"]), ("IN-BROK-ONECOL", [None, None]),
                        ("IN-BROK-ODD", ["Now", "Since Jan"])):
        [block] = engine_of(reader, name).blocks
        assert [(block.heads[column] or [None])[0] for column in block.columns] == heads, name
    [block] = engine_of(reader, "IN-BROK-SIGNS").blocks
    assert [[token.text for token in sorted(anchor.tokens.values(), key=lambda token: token.box[0])][0] for anchor in block.anchors][2:5] == ["200.00", "45.10", "(10.00)"]
    [block] = engine_of(reader, "IN-BROK-YTDFIRST").blocks
    assert [[token.text for token in sorted(anchor.tokens.values(), key=lambda token: token.box[0])] for anchor in block.anchors][0] == ["15,000.00", "17,400.00"]


def test_the_bad_the_twice_ending_and_the_c1_statements_read_as_printed(reader):
    bad = engine_of(reader, "IN-BROK-BAD")
    assert anchor_facts(bad)[6:] == [("ending_value", ["18,100.00", "18,100.00"]), ("ending_value", ["18,100.00"])]
    assert anchor_facts(engine_of(reader, "IN-BROK-TWOEND"))[6:] == [("ending_value", ["18,000.00", "18,000.00"]), ("ending_value", ["18,100.00"])]
    [table] = engine_of(reader, "IN-BROK-C1").tables
    assert [row[2][2] for row in facts(table)] == ["10,000.00", "3,573.56", "3,012.50", "1,413.94"]
    [table] = engine_of(reader, "IN-BROK-SOLD").tables
    assert [row.label for row in table.rows] == ["SYNTH TOTAL MARKET ETF", "SYNTH BOND INDEX FUND", "Cash & Sweep"] and facts(table)[2][2][2] == "4,426.44"


# === SC-179 step 4: other tables; pages with no table ========================================================================

def test_sc179_step4_dated_lines_are_an_activity_table_and_give_no_holding(reader):
    reading = engine_of(reader, "IN-BROK-ACTIVITY")
    [table] = reading.tables
    assert facts(table) == inf.BROK_ROWS
    [activity] = reading.other_tables
    assert (activity.kind, activity.title, activity.pages) == ("activity", "Activity", [1])
    assert [(row.label, [token.text for token in row.cells.values()]) for row in activity.rows] == [("10/15/2026 Dividend SYBX", ["45.10"]), ("10/20/2026 Deposit", ["500.00"])]
    assert reading.unplaced == [] and anchor_facts(reading) == inf.BROK_ANCHORS


def test_fr185_a_flat_page_has_no_table_and_none_of_its_lines_are_unplaced(reader):
    reading = engine_of(reader, "IN-FLAT")
    assert reading.tables == [] and reading.other_tables == [] and reading.anchors == [] and reading.unplaced == [] and reading.pages_without_tables == [1]
    assert [(key.page, key.last_four) for key in reading.keys] == [(1, "1111")]


# === SC-182 step 5 and the household page: account key lines =================================================================

@pytest.mark.parametrize("text", ["Account Number XXXX-1111", "Account No. XXXX-1111", "Account # XXXX-1111", "ACCOUNT NUMBER: XXXX-1111", "Linked Account Number XXXX-1111",
                                  "Account Number XXXX-1111 Individual", "Account No XXXX 1111", "Account Number ....1111"])
def test_sc182_step5_the_account_key_words_read_the_same_key(text):
    assert holding_tables.key_of_line(text) == "1111"


@pytest.mark.parametrize("text", ["Account XXXX-1111 Individual", "Account XXXX-3333", "Statement Period 10/01/2026 - 10/31/2026", "Account Number XX", "Account Summary", "Accounts Number 1234"])
def test_sc182_step5_a_bare_account_line_is_no_key(text):
    assert holding_tables.key_of_line(text) is None


def test_sc182_step5_the_key_words_are_the_fixed_list():
    assert holding_tables.KEY_WORDS == ("account number", "account no.", "account no", "account #")


def test_the_household_page_is_an_other_table_and_its_lines_are_never_holdings(reader):
    result = reader("IN-MULTI")
    reading = engine_of(reader, "IN-MULTI")
    assert [(key.page, key.last_four) for key in reading.keys] == [(2, "1111"), (3, "2222")] and reading.preamble_pages == [1]
    [household] = reading.other_tables
    assert (household.kind, household.pages, household.title) == ("household", [1], "Household Summary")
    assert [(row.label, [token.text for token in row.cells.values()]) for row in household.rows] == inf.MULTI_HOUSEHOLD
    assert [(table.pages, [row.label for row in table.rows]) for table in reading.tables] == [
        ([2], ["SYNTH TOTAL MARKET ETF", "SYNTH BOND INDEX FUND", "SYNTH GROWTH CO", "Cash & Sweep"]), ([3], ["SYNTH S&P 500 INDEX"])]
    assert [(anchor.page, anchor.kind, [token.text for token in anchor.tokens.values()]) for anchor in reading.anchors] == [
        (1, "other_total", ["23,250.00"]), (2, "ending_value", ["18,000.00"]), (3, "ending_value", ["5,250.00"])]
    # Page 3's one-holding table is read from its own cells: the headings and the total under it make its columns (plan G11).
    scale = fx.scale(result.pages[2].layout)
    last = reading.tables[1]
    assert facts(last) == [("SYNTH S&P 500 INDEX", "SYSP", ["10", "525.00", "5,250.00"])]
    close([column.extent[1] / scale for column in amount_columns(last)], [270, 330, 400])
    assert reading.unplaced == [] and reading.pages_without_tables == []


@pytest.mark.parametrize("name,keys", [("IN-MULTI-UNSURE", [(2, "1111"), (3, "2222"), (3, "1111")]), ("MULTI-SAME-KEY", [(2, "1111"), (3, "1111")]), ("MULTI-NO-TOTAL", [(2, "1111"), (3, "2222")])])
def test_the_key_lines_of_the_uncertain_statements(reader, name, keys):
    reading = engine_of(reader, name)
    assert [(key.page, key.last_four) for key in reading.keys] == keys and reading.preamble_pages == [1]
    if name == "MULTI-NO-TOTAL":
        assert reading.tables[1].total is None and [anchor.page for anchor in reading.anchors if anchor.kind == "ending_value"] == [2]


def test_a_single_key_file_has_no_preamble_and_a_part_reading_reads_only_its_lines(reader):
    one = engine_of(reader, "IN-BROK")
    assert one.preamble_pages == [] and [(key.page, key.last_four) for key in one.keys] == [(1, "1111")]
    result = reader("IN-MULTI")
    whole = holding_tables.read(result)
    page3 = {line.id for line in result.pages[2].layout.lines}
    part = holding_tables.read(result, keep=lambda line_id: line_id in page3)
    assert [(table.pages, [row.label for row in table.rows]) for table in part.tables] == [([3], ["SYNTH S&P 500 INDEX"])]
    assert [(anchor.page, anchor.kind) for anchor in part.anchors] == [(3, "ending_value")] and part.other_tables == [] and [key.last_four for key in part.keys] == ["2222"]
    assert part.pages_without_tables == [] and part.preamble_pages == []
    prepared = holding_tables.prepare(result)
    assert serialized(holding_tables.read(result, prepared_pages=prepared)) == serialized(whole)
    assert serialized(holding_tables.read(result, keep=lambda line_id: line_id in page3, prepared_pages=prepared)) == serialized(part)
    page12 = {line.id for page in result.pages[:2] for line in page.layout.lines}
    first = holding_tables.read(result, keep=lambda line_id: line_id in page12, preamble_pages=[1])
    assert first.preamble_pages == [1] and [table.pages for table in first.tables] == [[2]] and [row.label for row in first.other_tables[0].rows] == [label for label, _ in inf.MULTI_HOUSEHOLD]


# === The word lists (P3, FR-181) =============================================================================================

SPEC_LISTS = {
    "ending_value": ["ending value", "ending account value", "total account value", "account value", "total value", "ending balance", "closing value", "net account value",
                     "total portfolio value"],
    "holdings_total": ["total holdings", "total securities", "total investments", "total portfolio", "total market value"],
    "cash": ["cash", "cash & cash equivalents", "cash and sweep", "sweep", "core position", "money market", "cash balance"],
    "accrued_interest": ["accrued interest"],
    "beginning_value": ["beginning value", "beginning balance", "beginning account value", "opening value", "starting value", "prior value"],
    "flow": ["deposits", "contributions", "withdrawals", "distributions", "transfers in", "transfers out", "dividends", "interest", "income", "fees", "charges"],
    "change_in_value": ["change in value", "change in market value", "market change", "investment gain/loss", "gain/loss"],
    "information": ["vested balance", "vested value", "total cost basis", "unrealized gain/loss", "estimated annual income", "yield", "loan balance"],
}


@pytest.mark.parametrize("kind,phrase", [(kind, phrase) for kind, phrases in SPEC_LISTS.items() for phrase in phrases])
def test_fr181_every_phrase_of_the_spec_lists_is_its_kind_case_insensitive_with_dot_leaders_and_a_colon(kind, phrase):
    for label in (phrase, phrase.upper(), phrase.title() + ":", phrase.replace(" ", " ..... ", 1) if " " in phrase else phrase):
        found = holding_tables.anchor_kind(label)
        assert found is not None and found[0] == kind, label


@pytest.mark.parametrize("phrase", ["withdrawals", "distributions", "transfers out", "fees", "charges"])
def test_fr184_these_flows_are_money_out_and_the_rest_money_in(phrase):
    assert holding_tables.anchor_kind(phrase)[:2] == ("flow", "out")


@pytest.mark.parametrize("phrase", ["deposits", "contributions", "transfers in", "dividends", "interest", "income"])
def test_fr184_the_other_flows_are_money_in(phrase):
    assert holding_tables.anchor_kind(phrase)[:2] == ("flow", "in")


def test_fr181_joined_phrases_longest_phrase_first_and_the_other_rules():
    kind = holding_tables.anchor_kind
    assert kind("Dividends & Interest")[:2] == ("flow", "in") and kind("Deposits, Withdrawals")[0] == "flow" and kind("Gain/Loss")[0] == "change_in_value"
    assert kind("Accrued Interest")[0] == "accrued_interest" and kind("Total Account Value")[0] == "ending_value" and kind("Change in Value")[0] == "change_in_value"
    assert kind("Cash & Sweep")[0] == "cash" and kind("Vested Balance")[0] == "information" and kind("Interest and Accrued Interest") is None
    assert kind("Total") == ("total", None, "") and kind("Total Mutual Funds") == ("total_named", None, "mutual funds")
    assert kind("Cash and Dividends") is None  # Phrases of different kinds don't join.
    for not_a_phrase in ("Account", "Dividends reinvested", "SYNTH TOTAL MARKET ETF", "Balance", "Value", "Account Summary", "Pending settlement", ""):
        assert holding_tables.anchor_kind(not_a_phrase) is None, not_a_phrase


def test_fr181_the_word_lists_live_in_one_place_and_equal_the_spec(reader):
    words = holding_tables.ANCHOR_WORDS
    normalized = {kind: tuple(phrase.replace("&", "and") for phrase in phrases) for kind, phrases in SPEC_LISTS.items()}
    assert {kind: tuple(phrases) for kind, phrases in words.items()} == normalized
    assert holding_tables.table_title_kind("Balance by Source") == "balance_by_source" and holding_tables.table_title_kind("Your Asset Allocation") == "allocation"
    assert holding_tables.table_title_kind("Account Activity") == "activity" and holding_tables.table_title_kind("Mutual Funds") is None
    assert holding_tables.table_title_kind("Target Allocation Funds") is None


# === FR-185's accounting, determinism, purity ================================================================================

def recounted(result, number):
    """The page's label-and-amount lines recounted from the saved words, independently of the reader (tests/investment_engine_fixtures.py)."""
    view = PageView(shared_of(result.pages[number - 1]))
    rows = [[(word.text, view.box[word.id][0], view.box[word.id][2]) for word in row] for row in view.rows]
    return len(inf.label_and_amount_lines(rows, view.size))


def tallied(reading, number):
    """Rows (holding and other tables) + anchors + unplaced lines, plus a joined line that prints an amount (none do: a joined line has no amount in a column)."""
    rows = sum(1 for table in [*reading.tables, *reading.other_tables] for row in table.rows if row.page == number)
    return rows + sum(1 for anchor in reading.anchors if anchor.page == number) + sum(1 for item in reading.unplaced if item.page == number)


@pytest.mark.parametrize("name", [name for name in NATIVE if name != "IN-FLAT"])
def test_fr185_every_label_and_amount_line_is_a_row_an_anchor_a_row_of_another_table_or_unplaced(reader, name):
    result = reader(name)
    reading = holding_tables.read(result)
    for number in range(1, len(result.pages) + 1):
        if number in reading.pages_without_tables:
            continue  # The lines of a page with no table are not listed (the model reads them).
        assert tallied(reading, number) == recounted(result, number), (name, number)


def test_fr197_the_same_reading_gives_byte_identical_tables_and_anchors(reader):
    for name in ("IN-BROK-WRAP", "IN-MULTI", "IN-BROK-STRAY"):
        result = reader(name)
        assert serialized(holding_tables.read(result)) == serialized(holding_tables.read(result))
    again = fx.read_pdf(Path(tempfile.mkdtemp()), inf.FIXTURES["IN-BROK"]())
    assert serialized(holding_tables.read(again)) == serialized(holding_tables.read(reader("IN-BROK")))


def test_the_module_imports_no_record_code_and_makes_no_model_or_network_call():
    source = Path(holding_tables.__file__).read_text(encoding="utf-8")
    imports = [line for line in source.splitlines() if line.startswith(("from ", "import "))]
    assert not any(word in line for line in imports for word in ("extraction", "finance", "ledger", "requests", "httpx", "socket", "random", "datetime", "time", "charge_tables", "item_tables"))
    assert holding_tables.read.__module__ == "home_manager.documents.holding_tables"


# === SL-02: what the columns mean (finance/investment_tables.py) =============================================================
# Roles (FR-182), the holdings table (FR-183), the summary block's column (FR-184), the ending value and cash printed apart (FR-187), guesses, the adapter, the part
# reading and the account split rule (FR-193). Expected roles are written by hand from the contract's worked arithmetic, never taken from the code.

from decimal import Decimal
from types import SimpleNamespace

from home_manager.finance import investment_tables as it
from home_manager.finance.paystub_tables import PageMap

D = Decimal


def held(reader, source, **options):
    return it.read(reader(source), **options)


def role_edges(reader, source, holdings, number=0):
    """(right edge in points, role) of a holdings table's amount columns, left to right."""
    table = holdings.reading.tables[number]
    found = holdings.roles[number]
    scale = fx.scale(reader(source).pages[table.pages[0] - 1].layout)
    return [(column.extent[1] / scale, found.roles[column.id]) for column in amount_columns(table)]


def assert_roles(reader, source, holdings, expected, number=0):
    found = role_edges(reader, source, holdings, number)
    assert len(found) == len(expected), (found, expected)
    assert all(abs(edge - wanted) <= 2.0 and role == named for (edge, role), (wanted, named) in zip(found, expected)), (found, expected)


def how(holdings, number=0):
    """How each amount column's role was decided, left to right."""
    found = holdings.roles[number]
    return [found.decided_by.get(column.id) for column in amount_columns(holdings.reading.tables[number])]


def column_texts(holdings, role, number=0):
    table, found = holdings.reading.tables[number], holdings.roles[number]
    [column] = [column for column in table.columns if found.roles[column.id] == role]
    return [row.cells[column.id].text for row in table.rows if column.id in row.cells]


def evidence_lines(result):
    """The evidence lines of every page in order: anything with `.id` and `.text` (the same lines Record is given)."""
    lines = []
    for page in result.pages:
        mapping = PageMap(page)
        lines += [SimpleNamespace(id=line_id, text=mapping.text[line_id]) for line_id in mapping.order]
    return lines


BROK_ROLES = [(270, "quantity"), (330, "price"), (400, "value"), (460, "cost_basis"), (515, "gain")]


# --- SC-170 (a), (c), (d): IN-BROK, the unit cost column, no gain column ---------------------------------------------------------

def test_sc170_a_roles_quantity_price_value_by_product_cost_and_gain_by_arithmetic_percentages_other(reader):
    holdings = held(reader, "IN-BROK")
    assert_roles(reader, "IN-BROK", holdings, BROK_ROLES)
    assert how(holdings) == ["product", "product", "product", "arithmetic", "arithmetic"]
    [table] = holdings.reading.tables
    assert holdings.roles[0].roles[table.columns[0].id] == "other" and table.columns[0].kind == "text"  # The Symbol column.
    assert column_texts(holdings, "value") == ["10,000.00", "3,573.56", "3,002.50", "1,423.94"]
    assert column_texts(holdings, "quantity") == ["40", "152.347", "25"] and column_texts(holdings, "price") == ["250.00", "23.4567", "120.10"]
    assert column_texts(holdings, "cost_basis") == ["8,000.00", "3,600.00", "2,500.00"] and column_texts(holdings, "gain") == ["2,000.00", "-26.44", "502.50"]
    # Decided on three rows (the cash row prints a value only); each judged per share.
    assert holdings.roles[0].per_100 == {f"{table.id}-row-{number}": False for number in (1, 2, 3)}
    assert holdings.guesses == [] and holdings.notes == [] and holdings.reading.other_tables == [] and holdings.cash_apart is None
    assert [item.table.id for item in holdings.candidates] == [table.id] and holdings.candidates[0].product and holdings.candidates[0].sums


def test_sc170_a_the_ending_value_is_the_summary_blocks_this_period_amount_and_its_repeat_adds_no_note(reader):
    summary = held(reader, "IN-BROK").summary
    assert summary.ending_value == D("18000.00") and summary.ending.order == 6 and summary.ending.page == 1 and summary.ending_others == []
    assert summary.holdings_total is None and summary.accrued is None and summary.cash_anchors == []
    assert summary.sections == []


def test_sc170_c_the_unit_cost_column_is_other_the_value_is_market_value_and_the_cost_basis_is_the_next_column(reader):
    """IN-BROK-UNIT's right edges are r 265 / 312 / 380 / 430 / 488 / 543 (the contract's r 265 / 320 / 380 / 430 / 460 / 515, a positions-only deviation: see
    `inf.unit_pages`): quantity, price, value (r 380), unit cost (r 430, other), cost basis and gain. G18: (Quantity, Unit Cost, Cost Basis) also satisfies (a); the triple
    whose value adds up to the account total wins and Unit Cost, its middle column, is a unit cost."""
    holdings = held(reader, "IN-BROK-UNIT")
    assert_roles(reader, "IN-BROK-UNIT", holdings, [(265, "quantity"), (312, "price"), (380, "value"), (430, "other"), (488, "cost_basis"), (543, "gain")])
    assert how(holdings) == ["product", "product", "product", None, "arithmetic", "arithmetic"]
    assert column_texts(holdings, "value") == ["10,000.00", "3,573.56", "3,002.50", "1,423.94"] and column_texts(holdings, "cost_basis") == ["8,000.00", "3,600.00", "2,500.00"]
    money = {text for role in ("value", "price", "cost_basis") for text in column_texts(holdings, role)}
    assert not money & {"200.00", "23.63", "100.00"}  # No holding's value or price equals a Unit Cost value.
    assert holdings.guesses == []


def test_sc170_c_g18_second_rule_when_no_triple_adds_up_the_one_whose_value_is_the_minuend_of_a_cost_and_gain_pair_wins(reader):
    """IN-BROK-UNIT with every 18,000.00 printed as 17,999.00: no column adds up to a target, so (Quantity, Price, Market Value) wins over (Quantity, Unit Cost, Cost Basis)
    because Market Value - Cost Basis = Gain/Loss, and Cost Basis - anything isn't."""
    pages = [{"items": [(x, y, "17,999.00" if text == "18,000.00" else text) for x, y, text in page["items"]]} for page in inf.unit_pages()]
    holdings = it.read(reader(pages))
    assert not holdings.candidates[0].sums
    assert_roles(reader, pages, holdings, [(265, "quantity"), (312, "price"), (380, "value"), (430, "other"), (488, "cost_basis"), (543, "gain")])


def test_sc170_d_with_no_gain_column_and_no_heading_the_cost_column_is_other_and_there_is_no_guess(reader):
    holdings = held(reader, "IN-BROK-NOGAIN")
    assert_roles(reader, "IN-BROK-NOGAIN", holdings, [(270, "quantity"), (330, "price"), (400, "value"), (460, "other")])
    assert how(holdings) == ["product", "product", "product", None] and holdings.guesses == [] and holdings.notes == []


def test_sc170_d_with_no_gain_column_a_cost_heading_makes_the_column_the_cost_basis(reader):
    """FR-182 (c): with no gain column, a column is cost basis only by its heading."""
    rows = [(label, symbol, quantity, price, value, cost, "", pct) for label, symbol, quantity, price, value, cost, _, pct in inf.BROK_HOLDINGS]
    pages = [inf.page_of(inf.brok_items(rows=rows, head=inf.BROK_HEAD))]
    holdings = it.read(reader(pages))
    assert_roles(reader, pages, holdings, [(270, "quantity"), (330, "price"), (400, "value"), (460, "cost_basis")])
    assert how(holdings)[3] == "heading" and holdings.guesses == []


def test_sc170_the_cash_row_inside_the_table_is_a_holding_row_never_cash_printed_apart(reader):
    holdings = held(reader, "IN-BROK")
    assert holdings.cash_apart is None and holdings.summary.cash_anchors == []
    assert holdings.reading.tables[0].rows[3].cash_word


# --- FR-182 (a), G1: which of the pair is the quantity ----------------------------------------------------------------------------

@pytest.mark.parametrize("name,heads", [("IN-BROK", (["Quantity"], ["Price"], ["Market Value"], ["Cost Basis"], ["Gain/Loss"])),
                                        ("IN-BROK-ODD", (["Units"], ["Each"], ["Worth"], ["Paid"], ["Change"]))])
def test_sc171_a_b_known_and_unknown_headings_give_the_same_roles_and_no_guess(reader, name, heads):
    holdings = held(reader, name)
    assert_roles(reader, name, holdings, BROK_ROLES)
    assert [column.labels for column in amount_columns(holdings.reading.tables[0])] == list(heads)
    assert how(holdings) == ["product", "product", "product", "arithmetic", "arithmetic"] and holdings.guesses == []
    assert column_texts(holdings, "quantity") == ["40", "152.347", "25"]


def test_cr1_2_a_number_followed_by_shares_in_an_aligned_quantity_cell_is_a_quantity_while_one_inside_the_label_stays_label_text(reader):
    """CR1-2 (FR-178): `40 shares` and `25 shares` in the quantity column are quantities (the cell quotes the number), the column is found; `held 40 shares of` in a label is text."""
    holdings = held(reader, "IN-BROK-SHARES")
    assert_roles(reader, "IN-BROK-SHARES", holdings, BROK_ROLES)
    assert column_texts(holdings, "quantity") == ["40", "152.347", "25"] and column_texts(holdings, "value") == ["10,000.00", "3,573.56", "3,002.50", "1,423.94"]
    assert how(holdings)[:3] == ["product"] * 3 and holdings.guesses == []
    [row, *_] = holdings.reading.tables[0].rows
    assert row.label == "SYNTH TOTAL MARKET ETF"
    flat = held(reader, "IN-FLAT")  # Prose: the number and its unit are inside the label, never a cell.
    assert flat.reading.tables == [] or all("shares" in row.label for table in flat.reading.tables for row in table.rows)


def test_sc171_c_with_no_heading_and_price_left_of_quantity_the_decimals_decide_the_pair(reader):
    """G1: Price values at r 270 print two or more decimals everywhere and the Quantity values at r 330 print `40`, so r 270 is the price and r 330 the quantity."""
    holdings = held(reader, "IN-BROK-NOHEAD")
    assert_roles(reader, "IN-BROK-NOHEAD", holdings, [(270, "price"), (330, "quantity"), (400, "value"), (460, "cost_basis"), (515, "gain")])
    assert column_texts(holdings, "quantity") == ["40", "152.347", "25"] and column_texts(holdings, "price") == ["250.00", "23.4567", "120.10"]
    assert holdings.guesses == [] and [column.labels for column in amount_columns(holdings.reading.tables[0])] == [[]] * 5


@pytest.mark.parametrize("name", ["IN-BROK-2P-HEAD", "IN-BROK-2P-NOHEAD"])
def test_sc171_d_a_table_over_two_pages_has_one_set_of_roles_and_page_twos_rows_are_in_page_ones_columns(reader, name):
    holdings = held(reader, name)
    [table] = holdings.reading.tables
    assert table.pages == [1, 2] and [row.page for row in table.rows] == [1, 1, 2, 2]
    assert_roles(reader, name, holdings, BROK_ROLES)
    assert column_texts(holdings, "value") == ["10,000.00", "3,573.56", "3,002.50", "1,423.94"] and holdings.guesses == []
    assert holdings.summary.ending_value == D("18000.00") and holdings.summary.ending.page == 1 and holdings.summary.ending_others == []


def test_sc171_e_two_columns_that_both_add_up_give_the_right_most_as_the_value_and_one_guess(reader):
    holdings = held(reader, "IN-TWIN")
    assert_roles(reader, "IN-TWIN", holdings, [(400, "other"), (520, "value")])
    assert how(holdings) == [None, "guess"]
    assert [(guess.kind, guess.page, guess.table_id) for guess in holdings.guesses] == [("value_column", 1, "page-1-holdings-1")]
    assert holdings.notes == ["Page 1: two printed columns add up to the account total; the right-most was taken as the value."] == [guess.text for guess in holdings.guesses]
    assert column_texts(holdings, "value") == ["5,000.00", "2,000.00"] and holdings.summary.ending_value == D("7000.00")


def test_sc171_e_a_value_heading_breaks_the_tie_between_two_columns_that_add_up(reader):
    found = [inf.page_of(inf.k_header("Account XXXX-5555") + row_items_twin(heading=True))]
    holdings = it.read(reader(found))
    assert_roles(reader, found, holdings, [(400, "value"), (520, "other")])
    assert how(holdings) == ["heading", None] and holdings.guesses == []


def row_items_twin(heading):
    found = inf.row_items(728, [(40, "Fund"), (400, "Market Value", True), (520, "Prior", True)]) if heading else []
    found += inf.row_items(712, [(40, "SYNTH FUND A"), (400, "5,100.00", True), (520, "5,000.00", True)])
    found += inf.row_items(696, [(40, "SYNTH FUND B"), (400, "1,900.00", True), (520, "2,000.00", True)])
    return found + inf.amounts_at(664, "Ending Balance", (520, "7,000.00"))


def test_fr182_a_the_range_per_share_and_per_100_at_its_edges():
    """40 x 249.995 - 0.005 = 9,999.795 <= v <= 10,000.205 (the contract's worked range); per 100 only when per share fails."""
    forty, price, minor = D(40), D("250.00"), D("0.01")
    assert it.row_kind(forty, price, 2, D("9999.79"), minor) is None and it.row_kind(forty, price, 2, D("9999.80"), minor) == "share"
    assert it.row_kind(forty, price, 2, D("10000.20"), minor) == "share" and it.row_kind(forty, price, 2, D("10000.21"), minor) is None
    assert it.row_kind(D("152.347"), D("23.4567"), 4, D("3573.56"), minor) == "share"
    assert it.row_kind(D("1234.567"), D("10.12"), 2, D("12494.19"), minor) == "share" and it.row_kind(D("1234.567"), D("10.12"), 2, D("12499.99"), minor) == "share"
    assert it.row_kind(D(10000), D("99.875"), 3, D("9987.50"), minor) == "100" and it.row_kind(D(10000), D("99.875"), 3, D("998750.00"), minor) == "share"
    assert it.row_kind(D(10000), D("99.875"), 3, D("9987.60"), minor) is None


def test_fr182_a_g1_a_quantity_or_price_heading_decides_before_the_decimals_and_the_decimals_before_the_left_one():
    def column(*labels):
        return SimpleNamespace(labels=list(labels))
    token = lambda text: SimpleNamespace(kind="amount", value=(D(text), None, None))  # noqa: E731
    two = {1: token("250.00"), 2: token("23.4567")}
    mixed = {1: token("40.00"), 2: token("152.347")}
    heads = {"a": it.head_class(column("Quantity")), "b": it.head_class(column("Unit Price"))}
    assert heads == {"a": "quantity", "b": "price"}
    assert it.pair_order("a", "b", {"a": two, "b": mixed}, heads) == ("a", "b")  # The headings beat the decimals.
    assert it.pair_order("a", "b", {"a": two, "b": {1: token("40"), 2: token("25")}}, {"a": None, "b": None}) == ("b", "a")  # The whole numbers are the quantity.
    assert it.pair_order("a", "b", {"a": mixed, "b": mixed}, {"a": None, "b": None}) == ("a", "b")  # Else the left one.
    assert it.pair_order("a", "b", {"a": two, "b": mixed}, {"a": "price", "b": "quantity"}) == ("b", "a")


@pytest.mark.parametrize("label,expected", [("Quantity", "quantity"), ("Qty", "quantity"), ("Shares", "quantity"), ("Units", "quantity"), ("Par", "quantity"), ("Unit Price", "price"),
                                            ("Price", "price"), ("Share Price", "price"), ("NAV", "price"), ("Market Value", "value"), ("Balance", "value"), ("Ending Value", "value"),
                                            ("Cost Basis", "cost_basis"), ("Adjusted Cost", "cost_basis"), ("Gain/Loss", "gain"), ("Unrealized Gain/Loss", "gain"),
                                            ("Unit Cost", "other"), ("Weight", None), ("% of Account", None)])
def test_fr182_the_heading_words_are_the_fixed_lists_whole_words(label, expected):
    assert it.head_class(SimpleNamespace(labels=[label])) == expected


# --- FR-182 (c): cost basis and gain, the guess ---------------------------------------------------------------------------------------

def cost_pages(headed, swap=False):
    """IN-BROK with SYBX's cost 3,500.00 so no gain is negative (73.56). `swap` prints the gain column left of the cost column."""
    rows = inf.with_text(inf.BROK_HOLDINGS, 1, cost="3,500.00", gain="73.56")
    head = inf.BROK_HEAD if headed else None
    if swap:
        rows = [(label, symbol, quantity, price, value, gain, cost, pct) for label, symbol, quantity, price, value, cost, gain, pct in rows]
        head = (*inf.BROK_HEAD[:5], "Gain/Loss", "Cost Basis", inf.BROK_HEAD[7]) if headed else None
    return [inf.page_of(inf.brok_items(rows=rows, head=head))]


def test_fr182_c_no_negative_amount_and_no_heading_makes_the_left_column_the_cost_basis_with_a_guess(reader):
    pages = cost_pages(None)
    holdings = it.read(reader(pages))
    assert_roles(reader, pages, holdings, BROK_ROLES)
    assert how(holdings)[3:] == ["guess", "guess"]
    assert [(guess.kind, guess.page) for guess in holdings.guesses] == [("cost_column", 1)]
    assert holdings.notes == ["Page 1: the cost basis column was taken as the left of the two that make the gain."]


def test_fr182_c_headings_decide_the_pair_without_a_guess_even_when_the_gain_is_printed_left(reader):
    for swap in (False, True):
        pages = cost_pages(True, swap)
        holdings = it.read(reader(pages))
        assert_roles(reader, pages, holdings, [(270, "quantity"), (330, "price"), (400, "value"), (460, "gain" if swap else "cost_basis"), (515, "cost_basis" if swap else "gain")])
        assert how(holdings)[3:] == ["heading", "heading"] and holdings.guesses == []


# --- FR-182 (b), (d), (e): sum, heading, single --------------------------------------------------------------------------------------

def test_sc178_b_when_one_row_does_not_fit_the_range_the_sum_decides_the_value_and_the_headings_the_quantity_and_price(reader):
    holdings = held(reader, "IN-BROK-C1")
    assert_roles(reader, "IN-BROK-C1", holdings, BROK_ROLES)
    assert how(holdings) == ["heading", "heading", "sum", "arithmetic", "arithmetic"] and holdings.guesses == []
    assert column_texts(holdings, "value") == ["10,000.00", "3,573.56", "3,012.50", "1,413.94"] and column_texts(holdings, "gain") == ["2,000.00", "-26.44", "512.50"]
    assert not holdings.candidates[0].product and holdings.candidates[0].sums
    assert list(holdings.roles[0].per_100.values()) == [False, False, False]  # No row is per 100; the third fits neither (C1's issue in SL-04).


def test_fr182_e_one_amount_column_that_adds_up_to_nothing_is_the_value(reader):
    found = [inf.page_of(inf.k_header() + inf.row_items(728, [(40, "Investment"), (490, "Balance", True)])
                         + inf.row_items(712, [(40, "SYNTH 2050 TARGET FUND"), (490, "12,494.19", True)]) + inf.row_items(696, [(40, "SYNTH STABLE VALUE FUND"), (490, "2,000.00", True)])
                         + inf.amounts_at(664, "Ending Balance", (490, "99.00"))), ]
    holdings = it.read(reader(found))
    assert_roles(reader, found, holdings, [(490, "value")])
    assert how(holdings) == ["heading"]


def test_a_table_with_no_value_column_is_an_other_table(reader):
    """Two columns that add up to nothing and print no heading: no value column, so the table is another table (FR-182)."""
    items = [item for item in inf.k_header("Account XXXX-5555") + row_items_twin(heading=False) if "Ending Balance" not in str(item)]
    found = [inf.page_of(items + inf.amounts_at(664, "Ending Balance", (520, "7,001.00")))]
    holdings = it.read(reader(found))
    assert holdings.reading.tables == [] and [table.kind for table in holdings.reading.other_tables] == ["other"] and holdings.roles == [] and holdings.adapted == []


# --- SC-173: the summary block's column and signs ----------------------------------------------------------------------------------

def test_sc173_a_the_this_period_column_is_the_one_headed_this_period_and_c3_holds_on_it(reader):
    holdings = held(reader, "IN-BROK")
    summary = holdings.summary
    [block] = holdings.reading.blocks
    assert summary.this_period == block.columns[0] and block.heads[summary.this_period] == ["This Period"] and block.heads[block.columns[1]] == ["Year to Date"]
    amounts = it.block_amounts(summary)
    assert (amounts.beginning, amounts.flows, amounts.change, amounts.ending) == (D("17400.00"), [D("500.00"), D("-200.00"), D("45.10"), D("-10.00")], D("264.90"), D("18000.00"))
    assert amounts.beginning + sum(amounts.flows) + amounts.change == amounts.ending
    assert D("15000.00") not in (amounts.beginning, amounts.ending, summary.ending_value) and D("15000.00") not in amounts.flows  # No value comes from the Year to Date column.
    assert all(token.text != "15,000.00" for anchor in block.anchors for token in [it.token_of(anchor, summary.periods)])


def test_sc173_b_an_unsigned_withdrawal_is_money_out_and_a_fee_in_parentheses_is_negative(reader):
    amounts = it.block_amounts(held(reader, "IN-BROK-SIGNS").summary)
    assert amounts.flows == [D("500.00"), D("-200.00"), D("45.10"), D("-10.00")] and amounts.beginning + sum(amounts.flows) + amounts.change == amounts.ending


def test_sc173_c_year_to_date_printed_first_the_this_period_column_is_the_one_headed_so(reader):
    holdings = held(reader, "IN-BROK-YTDFIRST")
    [block] = holdings.reading.blocks
    assert block.heads[block.columns[0]] == ["Year to Date"] and block.heads[holdings.summary.this_period] == ["This Period"] and holdings.summary.this_period == block.columns[1]
    amounts = it.block_amounts(holdings.summary)
    assert amounts.beginning == D("17400.00") and amounts.ending == D("18000.00") and amounts.beginning + sum(amounts.flows) + amounts.change == amounts.ending


@pytest.mark.parametrize("name", ["IN-BROK-ONECOL", "IN-BROK-ODD"])
def test_sc173_d_with_no_this_period_heading_the_left_most_column_is_the_one(reader, name):
    holdings = held(reader, name)
    [block] = holdings.reading.blocks
    assert holdings.summary.this_period == block.columns[0]
    amounts = it.block_amounts(holdings.summary)
    assert amounts.beginning == D("17400.00") and amounts.beginning + sum(amounts.flows) + amounts.change == amounts.ending == D("18000.00")


@pytest.mark.parametrize("head", ["This Period", "Current Period", "This Statement", "Month", "Quarter", "this period", "Month to Date"])
def test_fr184_every_this_period_word_names_its_column(head):
    block = SimpleNamespace(columns=["a", "b"], heads={"a": ["Year to Date"], "b": [head]})
    assert it.this_period_column(block) == "b"
    assert it.this_period_column(SimpleNamespace(columns=["a", "b"], heads={"a": ["Now"], "b": ["Since Jan"]})) == "a"
    assert it.this_period_column(SimpleNamespace(columns=["a"], heads={})) == "a" and it.this_period_column(SimpleNamespace(columns=[], heads={})) is None


# --- SC-174: plan statements and FR-183's choice --------------------------------------------------------------------------------------

def test_sc174_a_the_funds_table_is_the_holdings_by_its_quantity_x_price_column_and_balance_by_source_is_another_table(reader):
    holdings = held(reader, "IN-401K")
    assert_roles(reader, "IN-401K", holdings, [(330, "quantity"), (400, "price"), (490, "value")])
    assert how(holdings) == ["product", "product", "product"] and holdings.guesses == [] and holdings.notes == []
    assert [row.label for row in holdings.reading.tables[0].rows] == ["SYNTH 2050 TARGET FUND", "SYNTH STABLE VALUE FUND"]
    assert holdings.roles[0].per_100 == {"page-1-holdings-1-row-1": False, "page-1-holdings-1-row-2": False}
    [other] = holdings.reading.other_tables
    assert other.kind == "balance_by_source" and other.title == "Balance by Source" and [row.label for row in other.rows] == ["Employee Deferral", "Employer Match"]
    assert other.total.tokens and [token.text for token in other.total.tokens.values()] == ["14,494.19"] and len(other.line_ids) == 3
    assert holdings.summary.holdings_total is not None and holdings.summary.ending_value == D("14494.19") and D("13994.19") not in (holdings.summary.ending_value,)
    assert [item.sums for item in holdings.candidates] == [True, True] and [item.product for item in holdings.candidates] == [True, False]


def test_sc174_b_the_funds_table_is_still_the_holdings_when_balance_by_source_is_printed_first(reader):
    holdings = held(reader, "401K-SOURCE-FIRST")
    assert [table.id for table in holdings.reading.tables] == ["page-1-holdings-2"] and [row.label for row in holdings.reading.tables[0].rows][0] == "SYNTH 2050 TARGET FUND"
    assert [table.kind for table in holdings.reading.other_tables] == ["balance_by_source"] and holdings.guesses == []
    assert_roles(reader, "401K-SOURCE-FIRST", holdings, [(330, "quantity"), (400, "price"), (490, "value")])


def test_sc174_c_the_table_the_models_rows_cite_is_the_holdings(reader):
    holdings = held(reader, "401K-NOUNITS")
    funds = next(table for table in holdings.candidates if table.table.rows[0].label == "SYNTH 2050 TARGET FUND").table
    chosen = it.choose(holdings, [holdings.lines_of[line] for row in funds.rows for line in row.line_ids])  # The model cites evidence line ids.
    assert [table.id for table in chosen.reading.tables] == [funds.id] and chosen.guesses == [] and chosen.notes == []
    assert_roles(reader, "401K-NOUNITS", chosen, [(490, "value")])
    assert how(chosen) == ["sum"]
    assert [table.kind for table in chosen.reading.other_tables] == ["balance_by_source"]
    assert [row.label for row in chosen.reading.tables[0].rows] == ["SYNTH 2050 TARGET FUND", "SYNTH STABLE VALUE FUND"] and column_texts(chosen, "value") == ["12,494.19", "2,000.00"]


def test_sc174_d_with_nothing_cited_the_first_table_in_reading_order_is_the_holdings_with_a_guess(reader):
    holdings = held(reader, "401K-NOUNITS")
    assert [row.label for row in holdings.reading.tables[0].rows] == ["SYNTH 2050 TARGET FUND", "SYNTH STABLE VALUE FUND"] and [table.kind for table in holdings.reading.other_tables] == ["balance_by_source"]
    assert [(guess.kind, guess.page) for guess in holdings.guesses] == [("holdings_table", 1)]
    assert holdings.notes == ["Page 1: more than one printed table adds up to the account total; the first was taken as the holdings."]
    assert [table.id for table in it.choose(holdings, []).reading.tables] == [holdings.reading.tables[0].id] and len(it.choose(holdings, []).guesses) == 1


def test_fr183_a_citation_of_the_other_table_makes_it_the_holdings_and_the_funds_table_the_loser(reader):
    holdings = held(reader, "401K-NOUNITS")
    source = next(item.table for item in holdings.candidates if item.table.kind == "balance_by_source")
    chosen = it.choose(holdings, [holdings.lines_of[source.rows[0].line_ids[0]]])
    assert [table.id for table in chosen.reading.tables] == [source.id] and chosen.guesses == []
    assert [row.label for table in chosen.reading.other_tables for row in table.rows] == ["SYNTH 2050 TARGET FUND", "SYNTH STABLE VALUE FUND"]


def test_fr183_a_lone_table_is_the_holdings_whatever_it_adds_up_to_and_tables_that_do_not_compete_are_all_holdings(reader):
    holdings = held(reader, "IN-BROK-BAD")
    assert len(holdings.reading.tables) == 1 and holdings.guesses == [] and not holdings.candidates[0].sums and holdings.candidates[0].product


# --- SC-176: bonds per 100 and a table mixing shares and bonds ---------------------------------------------------------------------------

def test_sc176_a_bonds_are_decided_per_100_with_the_total_and_accrued_interest_as_the_targets(reader):
    holdings = held(reader, "IN-BOND")
    assert_roles(reader, "IN-BOND", holdings, [(380, "quantity"), (440, "price"), (520, "value")])
    assert how(holdings) == ["product", "product", "product"]
    assert holdings.roles[0].per_100 == {"page-1-holdings-1-row-1": True, "page-1-holdings-1-row-2": True}  # The sweep row prints a value only.
    assert column_texts(holdings, "quantity") == ["10,000", "5,000"] and column_texts(holdings, "price") == ["99.875", "100.00"] and holdings.guesses == []
    summary = holdings.summary
    assert (summary.holdings_total is not None, summary.accrued_value, summary.ending_value) == (True, D("125.00"), D("15625.00"))
    assert holdings.cash_apart is None and holdings.candidates[0].sums  # 15,500.00 is the holdings total and the ending value less accrued interest.


def test_sc176_d_per_100_is_judged_per_row_in_a_table_that_mixes_shares_and_a_treasury(reader):
    holdings = held(reader, "BOND-MIXED")
    assert_roles(reader, "BOND-MIXED", holdings, BROK_ROLES)
    assert holdings.roles[0].per_100 == {"page-1-holdings-1-row-1": False, "page-1-holdings-1-row-2": False, "page-1-holdings-1-row-3": False, "page-1-holdings-1-row-4": True}
    assert column_texts(holdings, "value") == ["10,000.00", "3,573.56", "3,002.50", "9,987.50", "1,423.94"] and holdings.summary.ending_value == D("27987.50")
    assert [row.label for row in holdings.reading.tables[0].rows][3] == "US TREASURY NOTE" and holdings.reading.tables[0].rows[3].joined[0].text == "4.25% 08/15/2030 CUSIP 912828XY1"
    amounts = it.block_amounts(holdings.summary)
    assert amounts.beginning + sum(amounts.flows) + amounts.change == amounts.ending == D("27987.50")


# --- SC-177: cash printed apart ---------------------------------------------------------------------------------------------------------

def test_sc177_a_cash_below_the_total_is_recorded_when_the_holdings_without_it_do_not_make_the_ending_value_and_with_it_do(reader):
    holdings = held(reader, "IN-BROK-CASH")
    assert holdings.summary.holdings_total is not None and [token.text for token in holdings.summary.holdings_total.tokens.values()] == ["16,576.06"]
    assert [anchor.label for anchor in holdings.summary.cash_anchors] == ["cash and cash equivalents"] and holdings.cash_apart is holdings.summary.cash_anchors[0]
    assert [token.text for token in holdings.cash_apart.tokens.values()] == ["1,423.94"] and holdings.summary.ending_value == D("18000.00")
    assert_roles(reader, "IN-BROK-CASH", holdings, BROK_ROLES)
    assert holdings.guesses == []
    assert column_texts(holdings, "value") == ["10,000.00", "3,573.56", "3,002.50"]


def test_sc177_a_the_targets_include_the_ending_value_less_the_cash_and_the_accrued_interest_printed_apart(reader):
    """No holdings total is printed: the table's sum is the ending value less the cash printed below the total (and the accrued interest, when printed)."""
    cash = inf.amounts_at(488, "Cash & Cash Equivalents", (inf.VALUE, "1,423.94"))
    found = [inf.page_of(inf.brok_items(rows=inf.BROK_HOLDINGS[:3], total=("Total Account Value", "18,000.00"), total_y=520, extra=cash))]
    holdings = it.read(reader(found))
    assert holdings.summary.holdings_total is None and holdings.cash_apart is not None and holdings.candidates[0].sums and holdings.summary.ending_value == D("18000.00")
    summary = [*inf.BROK_SUMMARY[:-1], ("Ending Value", "18,100.00", "18,100.00")]
    interest = inf.amounts_at(504, "Accrued Interest", (inf.VALUE, "100.00")) + cash
    found = [inf.page_of(inf.brok_items(summary=summary, rows=inf.BROK_HOLDINGS[:3], total=("Total Account Value", "18,100.00"), total_y=520, extra=interest))]
    with_interest = it.read(reader(found))
    assert with_interest.summary.accrued_value == D("100.00") and with_interest.cash_apart is not None and with_interest.candidates[0].sums  # 16,576.06 + 1,423.94 = 18,100.00 - 100.00.


def test_sc177_b_c_cash_inside_the_table_or_already_counted_is_never_cash_printed_apart(reader):
    assert held(reader, "IN-BROK").cash_apart is None
    twice = held(reader, "IN-BROK-CASH-TWICE")
    assert [anchor.label for anchor in twice.summary.cash_anchors] == ["cash and cash equivalents"] and twice.cash_apart is None  # The holdings already make 18,000.00.
    assert column_texts(twice, "value") == ["10,000.00", "3,573.56", "3,002.50", "1,423.94"]


def test_sc177_d_a_short_cash_line_is_information_not_a_holding(reader):
    short = held(reader, "IN-BROK-CASH-SHORT")
    assert [anchor.label for anchor in short.summary.cash_anchors] == ["cash and cash equivalents"] and short.cash_apart is None  # 16,576.06 + 1,400.00 = 17,976.06.
    assert column_texts(short, "value") == ["10,000.00", "3,573.56", "3,002.50"]


# --- FR-187: the ending value, repeated and different ---------------------------------------------------------------------------------

def test_sc178_c_two_different_ending_values_the_first_on_the_first_page_is_used_and_the_others_are_named(reader):
    holdings = held(reader, "IN-BROK-TWOEND")
    summary = holdings.summary
    assert summary.ending_value == D("18000.00") and summary.ending.order == 6 and [it.value_of(anchor, summary.periods) for anchor in summary.ending_others] == [D("18100.00")]
    assert holdings.notes == ["The ending value is printed as 18,000.00 and 18,100.00; 18,000.00, the first on page 1, was used."]
    assert holdings.guesses == []


def test_sc178_a_two_endings_that_agree_add_no_note_and_a_total_that_disagrees_with_the_holdings_does_not_change_the_roles(reader):
    bad = held(reader, "IN-BROK-BAD")
    assert bad.summary.ending_value == D("18100.00") and bad.summary.ending_others == [] and bad.notes == []
    assert_roles(reader, "IN-BROK-BAD", bad, BROK_ROLES)
    assert how(bad)[:3] == ["product"] * 3 and bad.cash_apart is None


def test_fr187_the_ending_value_of_a_part_whose_first_page_prints_none_is_the_first_in_reading_order(reader):
    holdings = held(reader, "IN-MULTI")
    assert holdings.summary.ending_value == D("18000.00") and holdings.summary.ending.page == 2 and len(holdings.summary.ending_others) == 1
    assert holdings.notes == ["The ending value is printed as 18,000.00 and 5,250.00; 18,000.00, the first on page 2, was used."]


# --- The adapter (P4) ---------------------------------------------------------------------------------------------------------------

def test_the_adapted_table_is_record_s_shape_with_the_label_cell_then_one_cell_per_column_and_roles_by_cell_index(reader):
    holdings = held(reader, "IN-BROK")
    [table] = holdings.adapted
    assert table.source == "holding_engine" and table.id == "page-1-holdings-1" and table.page == 1 and table.pages == [1]
    assert table.roles == {1: "other", 2: "quantity", 3: "price", 4: "value", 5: "cost_basis", 6: "gain"} and holdings.engine_pages == {1}
    assert [row.id for row in table.rows] == [f"page-1-holdings-1-row-{number}" for number in (1, 2, 3, 4)] and [row.per_100 for row in table.rows] == [False] * 4
    first = table.rows[0]
    assert len(first.cells) == 7 and first.cells[0].quote == "SYNTH TOTAL MARKET ETF" and [cell.quote for cell in first.cells[1:]] == ["SYMX", "40", "250.00", "10,000.00", "8,000.00", "2,000.00"]
    assert first.symbol == "SYMX" and first.label == "SYNTH TOTAL MARKET ETF" and table.rows[3].symbol is None and [cell.quote for cell in table.rows[3].cells] == ["Cash & Sweep", "", "", "", "1,423.94", "", ""]
    assert first.line_id and first.line_ids and all(cell.line_id for cell in first.cells) and len(table.header_rows) == 1
    assert [cell.quote for cell in table.header_rows[0].cells[1:]] == ["Symbol", "Quantity", "Price", "Market Value", "Cost Basis", "Gain/Loss"]
    assert table.spans


def test_a_row_decided_per_100_carries_the_flag_and_a_joined_line_is_one_of_its_lines(reader):
    [table] = held(reader, "BOND-MIXED").adapted
    assert [row.per_100 for row in table.rows] == [False, False, False, True, False]
    assert len(table.rows[3].line_ids) == 2 and table.rows[3].joined[0].text == "4.25% 08/15/2030 CUSIP 912828XY1"


def test_the_tables_that_are_not_the_holdings_are_not_adapted(reader):
    holdings = held(reader, "IN-401K")
    assert [table.id for table in holdings.adapted] == ["page-1-holdings-1"] and holdings.engine_pages == {1}


# --- FR-193: parts, per-part reading and the split rule -----------------------------------------------------------------------------------

def parts_of(reader, source):
    result = reader(source)
    holdings = it.read(result)
    lines = evidence_lines(result)
    return holdings, lines, it.account_parts(holdings, lines)


def test_sc182_step1_in_multi_is_two_parts_on_pages_2_and_3_and_page_1_is_the_household_table(reader):
    holdings, lines, parts = parts_of(reader, "IN-MULTI")
    assert parts.certain and parts.reason is None and [part.last_four for part in parts.parts] == ["1111", "2222"] and [part.pages for part in parts.parts] == [[2], [3]]
    first, second = parts.parts
    assert first.first_line_id == lines[0].id and second.first_line_id.startswith("page-3-") and first.last_line_id.startswith("page-2-") and second.last_line_id == lines[-1].id
    assert [line.id for line in lines].index(second.first_line_id) == [line.id for line in lines].index(first.last_line_id) + 1  # Every line is in exactly one part.
    assert parts.household is not None and parts.household.kind == "household" and [row.label for row in parts.household.rows] == [label for label, _ in inf.MULTI_HOUSEHOLD]
    assert holdings.reading.preamble_pages == [1] and [table.pages for table in holdings.reading.tables] == [[2], [3]]


def line_ids_of(holdings, items):
    """The evidence line ids a part's tables and anchors lie on."""
    found = set()
    for table in items.reading.tables:
        found |= {holdings.lines_of.get(line, line) for row in table.rows for line in row.line_ids}
    found |= {holdings.lines_of.get(anchor.line_id, anchor.line_id) for anchor in items.reading.anchors}
    return found


def test_sc182_step1_each_part_is_read_on_its_own_lines_and_part_ones_ending_value_is_never_18000(reader):
    """The plan-level rule: each part's tables and anchors lie only on its own lines (part 1 has no anchor or row of page 2 and the reverse); part 1's ending value is
    5,250.00, never 18,000.00."""
    holdings, lines, parts = parts_of(reader, "IN-MULTI")
    own = []
    for part in parts.parts:
        ids = set(it.part_line_ids(lines, part))
        own.append((part, ids, it.for_lines(holdings, ids, holdings.reading.preamble_pages)))
    (part0, ids0, read0), (part1, ids1, read1) = own
    assert line_ids_of(holdings, read0) <= ids0 and line_ids_of(holdings, read1) <= ids1 and not ids0 & ids1
    assert [table.pages for table in read0.reading.tables] == [[2]] and [table.pages for table in read1.reading.tables] == [[3]]
    assert {anchor.page for anchor in read0.reading.anchors} <= {1, 2} and {anchor.page for anchor in read1.reading.anchors} == {3}
    assert not any(anchor.page == 2 for anchor in read1.reading.anchors) and not any(anchor.page == 3 for anchor in read0.reading.anchors)
    assert read0.summary.ending_value == D("18000.00") and read0.summary.ending_others == [] and read0.notes == []
    assert read1.summary.ending_value == D("5250.00") and read1.summary.ending_value != D("18000.00") and read1.summary.ending_others == [] and read1.notes == []
    assert all(token.text != "18,000.00" for anchor in read1.reading.anchors for token in anchor.tokens.values())
    assert column_texts(read0, "value") == ["10,000.00", "3,573.56", "3,002.50", "1,423.94"] and column_texts(read1, "value") == ["5,250.00"]
    assert_roles(reader, "IN-MULTI", read0, BROK_ROLES)
    assert how(read1) == ["product", "product", "product"] and read1.guesses == [] and read0.guesses == []
    assert [role for _, role in role_edges(reader, "IN-MULTI", read1)] == ["quantity", "price", "value"]
    assert read0.reading.pages_without_tables == [] and read1.reading.pages_without_tables == [] and read0.reading.preamble_pages == [1] and read1.reading.preamble_pages == []


def test_cr1_1_the_household_page_s_total_account_value_never_decides_the_first_part_s_ending_value(reader):
    """CR1-1 (FR-187, FR-193): a cover page printing `Total Account Value 23,250.00` is the household's, so account 1111's ending stays 18,000.00 on page 2; the household rows
    keep their own cross-check."""
    holdings, lines, parts = parts_of(reader, "IN-MULTI-COVER")
    first = it.for_lines(holdings, it.part_line_ids(lines, parts.parts[0]), holdings.reading.preamble_pages)
    assert first.summary.ending_value == D("18000.00") and first.summary.ending.page == 2 and first.summary.ending_others == [] and first.notes == []
    assert it.household_matches(holdings, parts.parts[0], D("18000.00")) and [part.pages for part in parts.parts] == [[2], [3]]


def test_cr1_4_each_part_is_judged_by_its_own_currency_so_a_headless_usd_account_keeps_its_quantity_and_price_in_a_kwd_file(reader):
    """CR1-4 (FR-182, A4): in a file read in the home currency KWD (a thousandth), the USD account's cent-rounded values don't agree with quantity x price; judged in its own
    currency (a cent) they do, and the account keeps its quantity, price and value columns."""
    result = reader("IN-MULTI-KWD")
    holdings = it.read(result, "KWD")
    lines = evidence_lines(result)
    parts = it.account_parts(holdings, lines)
    assert parts.certain and [part.last_four for part in parts.parts] == ["1111", "2222"]
    ids = it.part_line_ids(lines, parts.parts[1])
    assert [role for _, role in role_edges(reader, "IN-MULTI-KWD", it.for_lines(holdings, ids, holdings.reading.preamble_pages, "USD"))] == ["quantity", "price", "value"]
    assert [role for _, role in role_edges(reader, "IN-MULTI-KWD", it.for_lines(holdings, ids, holdings.reading.preamble_pages))] != ["quantity", "price", "value"]  # The file's currency.


def test_sc182_step1_part_ones_table_closes_on_its_own_total_not_part_twos_and_the_reverse(reader):
    holdings, lines, parts = parts_of(reader, "IN-MULTI")
    reads = [it.for_lines(holdings, it.part_line_ids(lines, part), holdings.reading.preamble_pages) for part in parts.parts]
    assert [[token.text for token in table.total.tokens.values()] for read in reads for table in read.reading.tables] == [["18,000.00"], ["5,250.00"]]


def test_the_household_rows_whose_last_four_and_amount_match_a_part_add_a_cross_check_each(reader):
    holdings, lines, parts = parts_of(reader, "IN-MULTI")
    matches = [it.household_matches(holdings, part, ending) for part, ending in zip(parts.parts, (D("18000.00"), D("5250.00")))]
    assert [[row.label for row in found] for found in matches] == [["Account XXXX-1111 Individual"], ["Account XXXX-2222 Roth IRA"]]
    assert it.household_matches(holdings, parts.parts[0], D("5250.00")) == [] and it.household_matches(holdings, parts.parts[1], D("18000.00")) == []  # Wrong account or value.
    assert it.household_matches(holdings, "2222", D("5250.00")) == matches[1] and it.household_matches(holdings, None, D("1")) == [] and it.household_matches(holdings, "1111", None) == []
    plain, _, _ = parts_of(reader, "IN-BROK")
    assert it.household_matches(plain, "1111", D("18000.00")) == []  # No household table.


@pytest.mark.parametrize("name,fours", [("IN-MULTI-UNSURE", "1111 and 2222"), ("MULTI-NO-TOTAL", "1111 and 2222"), ("MULTI-SAME-KEY", "1111 and 1111")])
def test_sc182_step4_an_uncertain_split_is_one_part_with_the_issue_text(reader, name, fours):
    """UNSURE: page 3 prints two different last fours; (i) a part with no ending value; (ii) two parts with the same key."""
    holdings, lines, parts = parts_of(reader, name)
    assert not parts.certain and len(parts.parts) == 1 and parts.parts[0].first_line_id == lines[0].id and parts.parts[0].last_line_id == lines[-1].id
    assert parts.reason == f"This statement may hold more than one account (accounts ending {fours} on pages 2 and 3); its holdings were read as one account. Check them."
    assert parts.reason.startswith("This statement may hold more than one account (") and parts.reason.endswith("its holdings were read as one account. Check them.")


def test_a_file_with_one_key_or_none_is_one_certain_part_with_no_reason(reader):
    for name, four in (("IN-BROK", "1111"), ("IN-BROK-2P-HEAD", "1111"), ("IN-BOND", "4444"), ("IN-FLAT", "1111")):
        holdings, lines, parts = parts_of(reader, name)
        assert parts.certain and parts.reason is None and len(parts.parts) == 1 and parts.parts[0].last_four == four
        assert parts.parts[0].first_line_id == lines[0].id and parts.parts[0].last_line_id == lines[-1].id
    _, _, none = parts_of(reader, "IN-401K")
    assert none.certain and len(none.parts) == 1 and none.parts[0].last_four is None


def continued_pages(reprint_key=True, second_total="18,000.00"):
    """IN-BROK over two pages where page 2 reprints the account number (a continuation page, one account)."""
    first = inf.header() + inf.summary_items() + inf.holdings_items(inf.BROK_HOLDINGS[:2])
    second = [(40, 780, "SYNTH BROKERAGE")] + ([(40, 768, "Account Number XXXX-1111")] if reprint_key else [])
    for number, row in enumerate(inf.BROK_HOLDINGS[2:]):
        second += inf.holding_line(724 - 16 * number, row)
    if second_total:
        second += inf.amounts_at(684, "Total Account Value", (inf.VALUE, second_total))
    return [inf.page_of(first), inf.page_of(second)]


def test_sc182_a_continuation_page_that_reprints_the_account_number_is_one_account(reader):
    pages = continued_pages()
    holdings = it.read(reader(pages))
    parts = it.account_parts(holdings, evidence_lines(reader(pages)))
    assert len(holdings.reading.keys) == 2 and parts.certain and len(parts.parts) == 1 and parts.parts[0].pages == [1, 2]  # Equal ending values (18,000.00 twice) merge.
    one_end = continued_pages(second_total=None)
    only = it.account_parts(it.read(reader(one_end)), evidence_lines(reader(one_end)))
    assert only.certain and len(only.parts) == 1  # At most one of the two blocks has an ending value.
    differ = continued_pages(second_total="18,100.00")
    different = it.account_parts(it.read(reader(differ)), evidence_lines(reader(differ)))
    assert not different.certain and len(different.parts) == 1 and different.reason.startswith("This statement may hold more than one account (")


def test_sc182_non_adjacent_blocks_of_one_account_are_uncertain(reader):
    """Accounts 1111, 2222, 1111 over three pages: the same account is printed non-adjacently."""
    pages = []
    for number, key in enumerate(("1111", "2222", "1111")):
        top = 700 - number
        items = [(40, 780, "SYNTH BROKERAGE"), (40, 768, f"Account Number XXXX-{key}")] + inf.holdings_items([("SYNTH FUND", "SYFN", "10", "100.00", "1,000.00", "", "", "50.0%")], 728 - 0 * top)
        items += inf.amounts_at(700, "Total Account Value", (inf.VALUE, "1,000.00"))
        pages.append(inf.page_of(items))
    holdings = it.read(reader(pages))
    parts = it.account_parts(holdings, evidence_lines(reader(pages)))
    assert not parts.certain and len(parts.parts) == 1 and "accounts ending 1111 and 2222 on pages 1, 2 and 3" in parts.reason


# --- Determinism, whole reads, purity ---------------------------------------------------------------------------------------------------

def facts_of(holdings):
    return json.dumps([[asdict(roles) for roles in holdings.roles], [asdict(guess) for guess in holdings.guesses], holdings.notes, sorted(holdings.engine_pages),
                       [(it.value_of(anchor, holdings.summary.periods), anchor.order) for anchor in holdings.reading.anchors],
                       [table.id for table in holdings.reading.tables], [table.id for table in holdings.reading.other_tables]], sort_keys=True, default=str)


def test_fr197_the_same_reading_gives_the_same_roles_guesses_notes_and_parts(reader):
    for name in ("IN-BROK", "IN-BROK-UNIT", "401K-NOUNITS", "IN-TWIN", "IN-MULTI", "BOND-MIXED", "IN-BROK-CASH"):
        result = reader(name)
        assert facts_of(it.read(result)) == facts_of(it.read(result))
    again = fx.read_pdf(Path(tempfile.mkdtemp()), inf.FIXTURES["IN-BROK"]())
    assert facts_of(it.read(again)) == facts_of(held(reader, "IN-BROK"))
    result = reader("IN-MULTI")
    one, two = it.read(result), it.read(result)
    assert it.account_parts(one, evidence_lines(result)) == it.account_parts(two, evidence_lines(result))


def test_a_part_reading_of_the_whole_file_is_the_whole_reading(reader):
    result = reader("IN-BROK")
    whole = it.read(result)
    lines = evidence_lines(result)
    again = it.for_lines(whole, [line.id for line in lines])
    assert facts_of(again) == facts_of(whole)


def test_a_reading_with_no_text_page_has_no_tables_roles_or_summary(reader):
    result = reader("IN-FLAT")
    holdings = it.read(result)
    assert holdings.reading.tables == [] and holdings.roles == [] and holdings.adapted == [] and holdings.guesses == [] and holdings.cash_apart is None and holdings.summary.ending is None
    assert it.block_amounts(holdings.summary) is None and holdings.reading.pages_without_tables == [1]


def test_the_investment_tables_module_is_pure():
    source = Path(it.__file__).read_text(encoding="utf-8")
    imports = [line for line in source.splitlines() if line.startswith(("from ", "import "))]
    assert not any(word in line for line in imports for word in ("extraction", "ledger", "requests", "httpx", "socket", "random", "datetime", "time", "investments", "store"))
    assert it.read.__module__ == "home_manager.finance.investment_tables"
