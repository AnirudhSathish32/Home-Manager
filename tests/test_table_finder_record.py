"""Record without the printed grid (specs/pdf-table-engine-table-finder/test-contract.md), Record side.

This file holds SL-01's checks, the P-checks (`pcheck_*`): each new synthetic fixture has the shape the contract intends when the real reader reads it (the
reader is unchanged by this feature, FR-208, so a P-check that passes on the baseline commit passes after it), the lines its stubs cite are the stated
`{table.id}-row-{n}` lines or plain lines, and the committed characterization baseline holds the contract's premises (CH-1 – CH-4, CH-7; G16). Later slices add
SC-190 – SC-197 and the API steps of SC-194 and SC-195 here.

Expected values are the contract's, written out by hand in tests/table_finder_fixtures.py, never what the code produced. A failed P-check is a fixture or reader
problem (move the fixture's geometry), never a reason to change an expected value.
"""

import json
from pathlib import Path

import pytest

import pdf_import_fixtures as fx
import statement_account_fixtures as sf
import table_finder_fixtures as tff
from home_manager.documents.layout_context import native_page
from test_pdf_imports import no_network  # noqa: F401  C-net: autouse, nothing here connects to a non-loopback address.

BASELINE = Path(__file__).resolve().parent / "table_finder_data" / "baseline.json"


def read(tmp_path, name):
    """The fixture, read by the real reader with no model: every page is native text with a words-only footer (a page that needed the vision model would fail)."""
    result = fx.read_pdf(tmp_path, tff.FIXTURES[name]())
    assert [page.method for page in result.pages] == ["embedded_text"]
    assert fx.nonspace(result.pages[0].layout.raw_text) >= fx.MINIMUM_FOOTER
    assert native_page(result.pages[0]) is True
    return result


def lines_of(result):
    return dict(sf.reading_lines(result))


def cited(node, found=None):
    """Every (line id, quote) a stub's answers cite, in order."""
    found = [] if found is None else found
    if isinstance(node, dict):
        if set(node) == {"line_id", "quote"}:
            found.append((node["line_id"], node["quote"]))
        for child in node.values():
            cited(child, found)
    elif isinstance(node, list):
        for child in node:
            cited(child, found)
    return found


def assert_cites_printed_quotes(stub, lines):
    """Every citation names a line of the reading and quotes text that line prints (the citation check of Record would otherwise fail the run)."""
    found = cited(stub)
    assert found
    for line_id, quote in found:
        assert line_id in lines and quote in lines[line_id], (line_id, quote)


def trade_lines(stub):
    return [[item["line_id"] for item in trade["evidence"]] for trade in stub["TradeLines"][0]["trades"]]


# === P-checks: the shape of each fixture ====================================================================================

@pytest.mark.parametrize("name", ["CF-GRID", "CF-LABEL", "TX-1099", "LN-GRID"])
def test_pcheck_every_new_fixture_is_one_native_text_page_ending_with_the_words_only_footer(tmp_path, name):
    result = read(tmp_path, name)
    # The reader flags TX-1099's lot grid `unresolved_columns` (box 2a's row leaves three cells blank): a native page all the same (`read` asserts it), as the
    # earlier table-engine fixtures with blank cells are; no other layout issue is allowed on any fixture.
    allowed = {"unresolved_columns"} if name == "TX-1099" else set()
    assert len(result.pages) == 1 and set(fx.layout(result, 1).issues) == allowed and set(fx.page_issue_codes(result, 1)) <= ({"pdf_layout_review"} if allowed else set())
    assert fx.footer_text(result, 1) == tff.FOOTER and not any(character.isdigit() for character in tff.FOOTER)  # No amount in the footer.
    assert tff.PCHECKS[name](result) is fx.layout(result, 1)


def test_pcheck_sc190_cf_grid_has_one_printed_table_with_seven_headings_and_two_trade_rows_and_the_stub_cites_them(tmp_path):
    result = read(tmp_path, "CF-GRID")
    layout = tff.pcheck_cf_grid(result)
    [table] = layout.tables
    assert (table.id, table.rows, table.columns, table.header_rows) == ("page-1-layout-table-1", 3, 7, [0])
    lines = lines_of(result)
    assert [line_id for line_id in lines if tff.GRID_MARK in line_id] == ["page-1-layout-table-1-row-0", "page-1-layout-table-1-row-1", "page-1-layout-table-1-row-2"]
    assert lines["page-1-layout-table-1-row-1"] == "Buy | SYNTH TOTAL MARKET ETF | SYMX | 10 | 250.00 | 4.95 | 2,504.95"
    assert lines["page-1-layout-table-1-row-2"] == "Buy | SYNTH GROWTH CO | SYGC | 20 | 120.10 | 0.00 | 2,402.00"
    stub = tff.stub_cf_grid(sf.reading_lines(result))
    assert trade_lines(stub) == [[line_id] for line_id in tff.EXP_CF_GRID_LINES]  # Each trade cites its grid row's line.
    assert_cites_printed_quotes(stub, lines)
    assert tff.stub_cf_grid(sf.reading_lines(result), amount_1="2,540.95")["TradeLines"][0]["trades"][0]["amount"] == "2,540.95"  # Variant (c): not printed in its line.
    assert "2,540.95" not in lines[tff.EXP_CF_GRID_LINES[0]]


def test_pcheck_sc190_cf_label_has_no_printed_table_and_the_stub_cites_its_labelled_lines(tmp_path):
    result = read(tmp_path, "CF-LABEL")
    assert tff.pcheck_cf_label(result).tables == []
    lines = lines_of(result)
    assert not [line_id for line_id in lines if tff.GRID_MARK in line_id]  # Every line is a plain line.
    [(_, first)] = [pair for pair in lines.items() if pair[1].startswith("Security: ")]
    assert first == "Security: SYNTH TOTAL MARKET ETF (SYMX)"
    stub = tff.stub_cf_label(sf.reading_lines(result))
    [cited_lines] = trade_lines(stub)
    assert [lines[line_id] for line_id in cited_lines] == ["Security: SYNTH TOTAL MARKET ETF (SYMX)", "Quantity: 10", "Price: 250.00", "Fees: 4.95", "Net Amount: 2,504.95"]
    assert_cites_printed_quotes(stub, lines)


def test_pcheck_sc191_tx_1099_has_one_lot_grid_whose_last_row_is_box_2a_and_the_div_boxes_are_plain_lines(tmp_path):
    result = read(tmp_path, "TX-1099")
    layout = tff.pcheck_tx_1099(result)
    [table] = layout.tables
    assert (table.id, table.rows, table.columns, table.header_rows) == ("page-1-layout-table-1", 4, 5, [0])
    lines = lines_of(result)
    assert [line_id for line_id in lines if tff.GRID_MARK in line_id] == [f"page-1-layout-table-1-row-{number}" for number in range(4)]
    assert lines["page-1-layout-table-1-row-3"].startswith("Box 2a Total capital gain distr.") and lines["page-1-layout-table-1-row-3"].endswith("85.25")
    plain = {text: line_id for line_id, text in lines.items() if tff.GRID_MARK not in line_id}
    assert "Box 1a Total ordinary dividends 412.50" in plain and "Box 1b Qualified dividends 300.00" in plain  # The DIV boxes are plain lines.
    stub = tff.stub_tx(sf.reading_lines(result))
    boxes = stub["TaxBoxes"][0]["boxes"]
    assert [(box["form"], box["box"], box["amount"], [item["line_id"] for item in box["evidence"]]) for box in boxes] == [
        ("1099-DIV", "1a", "412.50", [plain["Box 1a Total ordinary dividends 412.50"]]), ("1099-DIV", "1b", "300.00", [plain["Box 1b Qualified dividends 300.00"]]),
        ("1099-DIV", "2a", "85.25", ["page-1-layout-table-1-row-3"]), ("1099-DIV", "1a", "412.50", [plain["Box 1a Total ordinary dividends 412.50"]])]  # A repeated 1a.
    assert_cites_printed_quotes(stub, lines)


def test_pcheck_sc193_ln_grid_has_one_balance_table_and_the_stub_cites_both_values_on_its_second_row(tmp_path):
    result = read(tmp_path, "LN-GRID")
    layout = tff.pcheck_ln_grid(result)
    [table] = layout.tables
    assert (table.id, table.rows, table.columns, table.header_rows) == ("page-1-layout-table-1", 3, 6, [0])
    lines = lines_of(result)
    assert lines["page-1-layout-table-1-row-2"] == "10/01/2026 | Monthly payment | 1,850.00 | 414.40 | 1,435.60 | 280,831.20"
    stub = tff.stub_ln(sf.reading_lines(result))
    summary = stub["LoanDocumentSummary"][0]
    assert [item["line_id"] for field in ("principal_balance", "monthly_payment") for item in summary[field]["evidence"]] == ["page-1-layout-table-1-row-2"] * 2
    assert summary["interest_rate"]["evidence"][0]["line_id"] in lines and tff.GRID_MARK not in summary["interest_rate"]["evidence"][0]["line_id"]
    assert_cites_printed_quotes(stub, lines)


@pytest.mark.parametrize("which", ["RIGHT", "BAL", "DIR"])
def test_pcheck_sc192_st_fault_is_the_headed_withdrawals_deposits_balance_page_and_each_stub_cites_its_rows(tmp_path, which):
    result = read(tmp_path, "ST-FAULT")
    layout = tff.pcheck_st_fault(result)
    [grid] = fx.native_transactions_tables(result, 1)
    assert grid[0] == list(sf.HEADING5) and len(grid) == 4 and len(layout.tables) == 1  # One printed table: HEADING5 in row 0 and three body rows.
    lines = lines_of(result)
    stub = tff.stub_w(sf.reading_lines(result), which)
    rows = stub["Transactions"][0]["transactions"]
    assert [row["evidence"][0]["line_id"] for row in rows] == [f"page-1-layout-table-1-row-{number}" for number in (1, 2, 3)]
    expected = {"RIGHT": [("1,200.00", "debit"), ("2,500.00", "credit"), ("150.00", "credit")],  # 1,000.00 - 1,200.00 + 2,500.00 + 150.00 = 2,450.00
                "BAL": [("200.00", "debit"), ("2,300.00", "credit"), ("2,450.00", "credit")],  # 1,000.00 - 200.00 + 2,300.00 + 2,450.00 = 5,550.00
                "DIR": [("1,200.00", "debit"), ("2,500.00", "credit"), ("150.00", "debit")]}  # 1,000.00 - 1,200.00 + 2,500.00 - 150.00 = 2,150.00
    assert [(row["amount"], row["direction"]) for row in rows] == expected[which]
    for row in rows:  # Each amount is printed in the row it cites (the Balance cell for BAL).
        assert row["amount"] in lines[row["evidence"][0]["line_id"]]
    assert_cites_printed_quotes(stub, lines)


def test_pcheck_the_hand_worked_arithmetic_of_the_contracts_fixtures():
    assert 10 * 25000 + 495 == tff.EXP_CF_GRID_TRADES[0][-1] == 250495 and 20 * 12010 + 0 == tff.EXP_CF_GRID_TRADES[1][-1] == 240200
    assert 310000 - 250000 == 60000 and 180000 - 195000 == -15000  # The 1099-B lots' gains, in minor units: 600.00 and -150.00.
    assert (41250, 30000, 8525) == tuple(box[3] for box in tff.EXP_TX_BOXES)
    assert 100000 - 120000 + 250000 + 15000 == 245000  # STUB-W-RIGHT reconciles with the closing balance 2,450.00.
    assert 100000 - 20000 + 230000 + 245000 == 555000 != 245000  # STUB-W-BAL: 5,550.00.
    assert 100000 - 120000 + 250000 - 15000 == 215000 != 245000  # STUB-W-DIR: 2,150.00.
    assert 41230 + 143770 == 185000 and 41440 + 143560 == 185000 and 28124560 - 41440 == 28083120 == tff.EXP_LN["value_minor"]
    assert tff.EXP_LN["monthly_payment_minor"] == 185000


def test_pcheck_the_committed_baseline_records_the_contracts_premises():
    """tests/table_finder_data/baseline.json was written on START_HEAD by tests/table_finder_baseline.py (which exits 1 and writes nothing when a premise fails): CH-1 –
    CH-4 and CH-7 hold in it, and G16 (CF-LABEL's `cross_checks`) is recorded."""
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    grid, label = baseline["ch1"]["CF-GRID"], baseline["ch1"]["CF-LABEL"]
    assert grid["publication"] == {"reason": tff.TODAY_CF_GRID_REASON, "status": "blocked"}  # CH-1: no trade is recorded for CF-GRID today.
    assert tff.TODAY_CF_GRID_NOTE in grid["result"]["normalized"]["issues"]
    assert [trade["amount_minor"] for trade in label["result"]["normalized"]["trades"]] == [tff.TODAY_CF_LABEL_AMOUNT]  # CF-LABEL records one trade of 250495.
    assert baseline["ch1"]["g16_cf_label_cross_checks"] == label["result"]["normalized"]["cross_checks"] == 1  # G16: one trade whose quantity x price + fees holds.
    boxes = baseline["ch2"]["TX-1099"]["result"]["normalized"]["boxes"]
    assert [(box["form"], box["box"], box["amount_minor"]) for box in boxes] == tff.TODAY_TX_BOXES  # CH-2: 2a is left out today; 1a and 1b are recorded.
    assert tff.TODAY_CF_GRID_NOTE in baseline["ch2"]["TX-1099"]["result"]["normalized"]["issues"]
    assert [amount for _, amount, _ in baseline["ch3"]["ST-FAULT-BAL"]["transactions"]] == tff.TODAY_W_BAL_AMOUNTS  # CH-3: anchored to Withdrawals / Deposits today.
    assert tff.TODAY_LN_NOTE in baseline["ch4"]["LN-GRID"]["result"]["normalized"]["issues"]  # CH-4.
    cells = [cell for link in baseline["ch5"]["named"]["S"]["evidence_links"] if link["record_type"] == "transaction" for cell in link["locator"]["cell_ids"]]
    assert cells and all(cell.startswith("page-1-layout-table-1-row-") for cell in cells)  # CH-7: S's transaction locators name grid cells.
    assert set(baseline["ch7"]) == {"S", "RC-ONLINE"} and all(words for entry in baseline["ch7"].values() for words in entry["ids"].values())
