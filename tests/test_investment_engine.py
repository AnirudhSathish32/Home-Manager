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
    view = PageView(result.pages[0].layout)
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
    result = reader("IN-BROK-UNIT")
    [table] = engine_of(reader, "IN-BROK-UNIT").tables
    close(edges_of(result, table), [265, 320, 380, 430, 480])
    assert [row[2] for row in facts(table)] == [["40", "250.00", "10,000.00", "200.00", "8,000.00"], ["152.347", "23.4567", "3,573.56", "23.63", "3,600.00"],
                                              ["25", "120.10", "3,002.50", "100.00", "2,500.00"], ["", "", "1,423.94", "", ""]]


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
    view = PageView(result.pages[0].layout)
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
    view = PageView(result.pages[number - 1].layout)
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
