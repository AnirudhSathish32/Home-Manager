"""Synthetic PDF fixtures, stubs, expected values and P-checks for specs/pdf-table-engine-table-finder (test-contract.md "Fixtures"; plan P9).

Builders return `make_pdf` pages (positioned-item dicts, 10 pt Helvetica, page 612 x 792). A right-aligned cell is placed by its right edge, the left x
being the edge less the cell's Helvetica width (`table_engine_fixtures.put`), as every fixture of the earlier table-engine phases does. Every page ends with
the words-only footer `FOOTER` at (40, 40), so the reader never sends it to the vision model and no amount is in it. Header lines are at x 40 from y 780
down, 12 pt apart; table rows 16 pt apart.

Expected values are the contract's, written out by hand with its arithmetic in the comments, never computed from the code under test. A P-check that fails
moves a fixture's geometry, never an expected value. The reader is unchanged by this feature (FR-208), so a P-check that passes on the baseline commit passes
after it.

Names: `CF_GRID`, `CF_LABEL`, `TX_1099`, `LN_GRID` are the fixtures (ST-FAULT is `statement_account_fixtures.w_pages`, G12); `stub_*` build the model's answers
(`by_schema`) from the reading's lines, each citing the line found by a needle in the request's own lines; `TODAY_*` are what today's code records (the
premises of CH-1 – CH-4), `EXP_*` what the feature records after the change; `pcheck_*` assert a reading has the intended shape.
"""

from pdf_import_fixtures import footer
import statement_account_fixtures as sf
from table_engine_fixtures import put, row_items

FOOTER = "This document is for your records. Amounts are in US dollars."
MISSING = sf.MISSING
GRID_MARK = "-layout-table-"  # The id every printed grid's table and row carries (`pdf_layout`): a grid is never an engine's table.
HEADINGS_SENTENCE = "Use reported_tables headings to identify each amount's column"


def page_of(items):
    return {"items": [*items, footer(FOOTER, 40)]}


def lines_at(texts, top=780, step=12):
    """The header lines: x 40, from y = top, `step` apart."""
    return [(40, top - step * index, text) for index, text in enumerate(texts)]


def labelled(*lines):
    """Lines printed as one text item each at x 40: (y, text) pairs."""
    return [(40, y, text) for y, text in lines]


# --- CF-GRID: a purchase confirmation with a headed trade grid (FR-213) ---------------------------------------------------------------------------------

CF_HEADER = ("SYNTH SECURITIES", "Trade Confirmation", "Account Number XXXX-3344", "Trade Date 11/02/2026")
CF_HEADING = ("Action", "Security", "Symbol", "Quantity", "Price", "Fees", "Settlement")
# (y, action, security, symbol, quantity, price, fees, settlement): quantity, price, fees and settlement are right-aligned at 350, 420, 480 and 570.
CF_ROWS = [(684, "Buy", "SYNTH TOTAL MARKET ETF", "SYMX", "10", "250.00", "4.95", "2,504.95"),
           (668, "Buy", "SYNTH GROWTH CO", "SYGC", "20", "120.10", "0.00", "2,402.00")]
CF_EDGES = (350, 420, 480, 570)


def cf_row(y, action, security, symbol, quantity, price, fees, settlement):
    return row_items(y, [(40, action), (90, security), (270, symbol), *zip(CF_EDGES, (quantity, price, fees, settlement), (True,) * 4)])


def cf_grid_pages():
    items = lines_at(CF_HEADER)
    items += row_items(700, [(40, "Action"), (90, "Security"), (270, "Symbol"), *((edge, text, True) for edge, text in zip(CF_EDGES, CF_HEADING[3:]))])
    for row in CF_ROWS:
        items += cf_row(*row)
    return [page_of(items)]


# CF-LABEL: the same first trade as labelled values, each line one text item at x 40 (so no columns): the control.
CF_LABEL_LINES = ((720, "Action: Buy"), (708, "Security: SYNTH TOTAL MARKET ETF (SYMX)"), (696, "Quantity: 10"), (684, "Price: 250.00"), (672, "Fees: 4.95"),
                  (660, "Net Amount: 2,504.95"))


def cf_label_pages():
    return [page_of(lines_at(CF_HEADER) + labelled(*CF_LABEL_LINES))]


# --- TX-1099: a consolidated 1099 page (FR-213) -----------------------------------------------------------------------------------------------------------

TX_HEADER = ("SYNTH SECURITIES", "2026 Consolidated Form 1099", "Account Number XXXX-3344", "Tax Year 2026", "Date Issued 01/31/2027")
TX_DIV = ((712, "Form 1099-DIV Dividends and Distributions"), (696, "Box 1a Total ordinary dividends 412.50"), (684, "Box 1b Qualified dividends 300.00"))
TX_TITLE = (656, "Form 1099-B Proceeds From Broker Transactions")
TX_HEADING = ("Description", "Date Sold", "Proceeds", "Cost Basis", "Gain or Loss")
# (y, description, date sold, proceeds, cost basis, gain): the lot grid's body rows; the last is the DIV box 2a on a grid row (G5).
TX_ROWS = [(620, "SYNTH GROWTH CO", "06/15/2026", "3,100.00", "2,500.00", "600.00"),  # 3,100.00 - 2,500.00 = 600.00
           (604, "SYNTH BOND INDEX FUND", "09/01/2026", "1,800.00", "1,950.00", "-150.00"),  # 1,800.00 - 1,950.00 = -150.00
           (588, "Box 2a Total capital gain distr.", "", "", "", "85.25")]
TX_EDGES = (400, 480, 570)


def tx_1099_pages():
    items = lines_at(TX_HEADER) + labelled(*TX_DIV, TX_TITLE)
    items += row_items(636, [(40, "Description"), (230, "Date Sold"), *((edge, text, True) for edge, text in zip(TX_EDGES, TX_HEADING[2:]))])
    for y, description, sold, proceeds, cost, gain in TX_ROWS:
        items += row_items(y, [(40, description), (230, sold), *((edge, text, True) for edge, text in zip(TX_EDGES, (proceeds, cost, gain)))])
    return [page_of(items)]


# --- LN-GRID: a loan statement with a headed balance table (FR-213) -------------------------------------------------------------------------------------

LN_HEADER = ("SYNTH MORTGAGE CO", "Loan Statement", "Loan Number XXXX-5566", "Statement Date 11/01/2026", "Interest Rate 6.25%")
LN_HEADING = ("Date", "Description", "Payment", "Principal", "Interest", "Principal Balance")
# (y, date, description, payment, principal, interest, balance): right edges 360, 430, 500 and 590.
LN_ROWS = [(684, "09/01/2026", "Monthly payment", "1,850.00", "412.30", "1,437.70", "281,245.60"),  # 412.30 + 1,437.70 = 1,850.00
           (668, "10/01/2026", "Monthly payment", "1,850.00", "414.40", "1,435.60", "280,831.20")]  # 414.40 + 1,435.60 = 1,850.00; 281,245.60 - 414.40 = 280,831.20
LN_EDGES = (360, 430, 500, 590)


def ln_grid_pages():
    items = lines_at(LN_HEADER)
    items += row_items(700, [(40, "Date"), (120, "Description"), *((edge, text, True) for edge, text in zip(LN_EDGES, LN_HEADING[2:]))])
    for y, date, description, *amounts in LN_ROWS:
        items += row_items(y, [(40, date), (120, description), *((edge, text, True) for edge, text in zip(LN_EDGES, amounts))])
    return [page_of(items)]


FIXTURES = {"CF-GRID": cf_grid_pages, "CF-LABEL": cf_label_pages, "TX-1099": tx_1099_pages, "LN-GRID": ln_grid_pages, "ST-FAULT": sf.w_pages}


# --- The model's answers (STUB-*), from the reading's lines ---------------------------------------------------------------------------------------------

def line_of(lines, needle):
    """The (id, text) of the line starting with the needle (cells joined by ` | ` ignored), else the one line containing it. `lines` are (id, text) pairs."""
    starts = [pair for pair in lines if sf.spaced(pair[1]).startswith(needle)]
    found = starts or [pair for pair in lines if needle in sf.spaced(pair[1])]
    assert found, f"{needle!r} is on no line"
    return found[0]


def cite(lines, needle, quote=None):
    line_id, text = line_of(lines, needle)
    return [{"line_id": line_id, "quote": quote if quote is not None else text}]


def stated(lines, value, needle, quote=None):
    """A summary value the stub gives: `value` cited at the line starting with `needle`, the quote that line's whole text unless given."""
    return {"value": value, "status": "proposed", "evidence": cite(lines, needle, quote)}


def summary_of(kind, lines, found):
    """Every field of the kind's summary schema: the given ones, the rest missing."""
    return sf.fill(kind, found)


def confirmation_summary(lines):
    """The summary of both confirmations: institution and account name from the first line, reference 3344, trade date 2026-11-02, currency USD."""
    return summary_of("investment_confirmation", lines, {
        "institution": stated(lines, "SYNTH SECURITIES", "SYNTH SECURITIES"), "account_name": stated(lines, "Brokerage", "SYNTH SECURITIES"),
        "account_reference": stated(lines, "3344", "Account Number", "3344"), "trade_date": stated(lines, "2026-11-02", "Trade Date", "11/02/2026"),
        "currency": stated(lines, "USD", "This document is for your records", "US dollars")})


def confirmation_classification(lines):
    return {"document_type": "investment_confirmation", "evidence": cite(lines, "Trade Confirmation"), "issuer": stated(lines, "SYNTH SECURITIES", "SYNTH SECURITIES"),
            "document_date": stated(lines, "2026-11-02", "Trade Date", "11/02/2026")}


def trade(lines, cited, description, symbol, kind, quantity, price, fees, amount, action="buy"):
    """One `TradeLines` entry citing the lines starting with each needle in `cited` (a tuple), whole text as the quote."""
    return {"action": action, "description": description, "identifier": symbol, "instrument_class": kind, "quantity": quantity, "price": price, "amount": amount,
            "principal": None, "face_value": None, "fees": fees, "rate": None, "issue_date": None, "maturity_date": None,
            "evidence": [item for needle in cited for item in cite(lines, needle)]}


def stub_cf_grid(lines, amount_1="2,504.95"):
    """STUB-CF-GRID: both trades cited on their grid rows. `amount_1` is trade 1's amount (SC-190 variant (c) gives `2,540.95`, not printed in its line)."""
    return {"Classification": [confirmation_classification(lines)], "InvestmentConfirmationSummary": [confirmation_summary(lines)],
            "TradeLines": [{"trades": [trade(lines, ("Buy SYNTH TOTAL MARKET ETF",), "SYNTH TOTAL MARKET ETF", "SYMX", "etf", "10", "250.00", "4.95", amount_1),
                                       trade(lines, ("Buy SYNTH GROWTH CO",), "SYNTH GROWTH CO", "SYGC", "stock", "20", "120.10", "0.00", "2,402.00")]}]}


def stub_cf_label(lines):
    """STUB-CF-LABEL: the classification and summary of STUB-CF-GRID; one trade, trade (1)'s values, evidence lines 708 – 660."""
    cited = ("Security: SYNTH TOTAL MARKET ETF", "Quantity: 10", "Price: 250.00", "Fees: 4.95", "Net Amount: 2,504.95")
    return {"Classification": [confirmation_classification(lines)], "InvestmentConfirmationSummary": [confirmation_summary(lines)],
            "TradeLines": [{"trades": [trade(lines, cited, "SYNTH TOTAL MARKET ETF", "SYMX", "etf", "10", "250.00", "4.95", "2,504.95")]}]}


def tax_box(lines, needle, box, label, amount, form="1099-DIV", quote=None):
    return {"form": form, "box": box, "label": label, "amount": amount, "evidence": cite(lines, needle, quote)}


def stub_tx(lines):
    """STUB-TX: the DIV boxes 1a and 1b on their label lines, 2a on the lot grid's last row, and 1a again (a repeated box). No lot is answered as a box (R2)."""
    summary = summary_of("investment_tax_form", lines, {
        "institution": stated(lines, "SYNTH SECURITIES", "SYNTH SECURITIES"), "account_reference": stated(lines, "3344", "Account Number", "3344"),
        "tax_year": stated(lines, "2026", "Tax Year", "2026"), "document_date": stated(lines, "2027-01-31", "Date Issued", "01/31/2027"),
        "currency": stated(lines, "USD", "This document is for your records", "US dollars")})
    classified = {"document_type": "investment_tax_form", "evidence": cite(lines, "2026 Consolidated Form 1099"),
                  "issuer": stated(lines, "SYNTH SECURITIES", "SYNTH SECURITIES"), "document_date": stated(lines, "2027-01-31", "Date Issued", "01/31/2027")}
    boxes = [tax_box(lines, "Box 1a Total ordinary dividends", "1a", "Total ordinary dividends", "412.50"),
             tax_box(lines, "Box 1b Qualified dividends", "1b", "Qualified dividends", "300.00"),
             tax_box(lines, "Box 2a Total capital gain distr.", "2a", "Total capital gain distr.", "85.25"),
             tax_box(lines, "Box 1a Total ordinary dividends", "1a", "Total ordinary dividends", "412.50")]
    return {"Classification": [classified], "InvestmentTaxFormSummary": [summary], "TaxBoxes": [{"boxes": boxes}]}


def stub_ln(lines):
    """STUB-LN: the principal balance and the monthly payment both cited on the y 668 grid row (`Principal Balance` is the field's own heading; `Payment` is not
    `monthly payment`), the rate on its line, the period end on the statement date."""
    row = "10/01/2026"
    summary = summary_of("loan_document", lines, {
        "institution": stated(lines, "SYNTH MORTGAGE CO", "SYNTH MORTGAGE CO"), "account_name": stated(lines, "Mortgage", "Loan Statement"),
        "account_reference": stated(lines, "5566", "Loan Number", "5566"), "period_end": stated(lines, "2026-11-01", "Statement Date", "11/01/2026"),
        "principal_balance": stated(lines, "280,831.20", row, "280,831.20"), "monthly_payment": stated(lines, "1,850.00", row, "1,850.00"),
        "interest_rate": stated(lines, "6.25%", "Interest Rate", "6.25%"), "currency": stated(lines, "USD", "This document is for your records", "US dollars")})
    classified = {"document_type": "loan_document", "evidence": cite(lines, "Loan Statement"), "issuer": stated(lines, "SYNTH MORTGAGE CO", "SYNTH MORTGAGE CO"),
                  "document_date": stated(lines, "2026-11-01", "Statement Date", "11/01/2026")}
    return {"Classification": [classified], "LoanDocumentSummary": [summary]}


def stub_w(lines, which="RIGHT"):
    """STUB-W-RIGHT / STUB-W-BAL / STUB-W-DIR for ST-FAULT (`sf.w_pages`; summary `sf.w_summary`). RIGHT: the printed amounts (w1 1,200.00 debit, w2 2,500.00
    credit, w3 150.00 credit; 1,000.00 - 1,200.00 + 2,500.00 + 150.00 = 2,450.00, which holds). BAL: `sf.w_rows`, each amount its Balance cell (200.00 debit,
    2,300.00 credit, 2,450.00 credit; 1,000.00 - 200.00 + 2,300.00 + 2,450.00 = 5,550.00, which is not 2,450.00). DIR: RIGHT with w3 a debit (1,000.00 - 1,200.00 +
    2,500.00 - 150.00 = 2,150.00, which is not 2,450.00)."""
    if which == "BAL":
        rows = sf.w_rows(lines)
    else:
        directions = ("debit", "credit", "debit" if which == "DIR" else "credit")
        rows = [sf.stub_row(lines, sf.printed_to_iso(date), description, withdrawal or deposit, direction, f"{date} {description}")
                for (_, date, description, withdrawal, deposit, _, _), direction in zip(sf.W_ROWS, directions)]
    return {"Classification": [sf.classified(lines, "bank_statement", "2026-08-31")], "BankStatementSummary": [sf.w_summary(lines)], "Transactions": [{"transactions": rows}]}


# --- Expected values (the contract's, by hand) ----------------------------------------------------------------------------------------------------------

# CH-1, today (the premise): CF-GRID records no trade; CF-LABEL one trade of 250,495.
TODAY_CF_GRID_REASON = "The institution, trade date or trades were not found, so nothing was recorded."
TODAY_CF_GRID_NOTE = "A table row with an unresolved required amount was left out of the ledger; review the source."
TODAY_CF_LABEL_AMOUNT = 250495  # 10 x 250.00 + 4.95 = 2,504.95
# CH-2, today: box 2a is cited on the lot grid's row, which has no amount or total heading, so it is left out; 1a and 1b are recorded.
TODAY_TX_BOXES = [("1099-DIV", "1a", 41250), ("1099-DIV", "1b", 30000)]
# CH-3, today, on ST-FAULT with STUB-W-BAL: the amounts are anchored to Withdrawals / Deposits although the stub gave the Balance cells.
TODAY_W_BAL_AMOUNTS = [-120000, 250000, 15000]
# CH-4, today: the monthly payment's note.
TODAY_LN_NOTE = "Monthly payment has no unambiguous native source cell; check its column."

# After the change (SC-190 – SC-193), by hand: the model's cited values stand.
EXP_CF_GRID_TRADES = [("buy", "SYNTH TOTAL MARKET ETF", "SYMX", "etf", "10", 25000, 495, 250495),  # 10 x 250.00 + 4.95 = 2,504.95
                      ("buy", "SYNTH GROWTH CO", "SYGC", "stock", "20", 12010, 0, 240200)]  # 20 x 120.10 + 0.00 = 2,402.00
EXP_CF_GRID_LINES = ["page-1-layout-table-1-row-1", "page-1-layout-table-1-row-2"]
EXP_CF_CROSS_CHECKS = 2
EXP_TX_BOXES = [("1099-DIV", "1a", "Total ordinary dividends", 41250), ("1099-DIV", "1b", "Qualified dividends", 30000),
                ("1099-DIV", "2a", "Total capital gain distr.", 8525)]
EXP_W_RIGHT = [("2026-08-03", -120000, "RENT"), ("2026-08-15", 250000, "PAYROLL"), ("2026-08-20", 15000, "REFUND SHOP")]
EXP_W_BAL = [("2026-08-03", -20000, "RENT"), ("2026-08-15", 230000, "PAYROLL"), ("2026-08-20", 245000, "REFUND SHOP")]
EXP_W_DIR = [("2026-08-03", -120000, "RENT"), ("2026-08-15", 250000, "PAYROLL"), ("2026-08-20", -15000, "REFUND SHOP")]
EXP_LN = {"value_minor": 28083120, "monthly_payment_minor": 185000, "annual_rate_bp": 625, "period_end": "2026-11-01"}


# --- P-checks: the shape each fixture has when the real reader reads it ---------------------------------------------------------------------------------

def grids(result, number=1):
    """The page's printed tables as grids of cell text, in the reader's order."""
    layout = result.pages[number - 1].layout
    return [[[next(cell.text for cell in table.cells if cell.row == r and cell.column == c) for c in range(table.columns)] for r in range(table.rows)]
            for table in layout.tables]


def native(result, number=1):
    from home_manager.documents.layout_context import native_page
    page = result.pages[number - 1]
    assert page.method == "embedded_text" and native_page(page) is True, (page.method, page.layout.issues if page.layout else None)
    return page.layout


def pcheck_cf_grid(result):
    layout = native(result)
    assert [table.id for table in layout.tables] == ["page-1-layout-table-1"]
    [grid] = grids(result)
    assert grid[0] == list(CF_HEADING) and len(grid) == 3, grid
    assert grid[1:] == [[row[1], row[2], row[3], *row[4:]] for row in CF_ROWS]
    return layout


def pcheck_cf_label(result):
    layout = native(result)
    assert layout.tables == []
    return layout


def pcheck_tx_1099(result):
    layout = native(result)
    assert [table.id for table in layout.tables] == ["page-1-layout-table-1"]
    [grid] = grids(result)
    assert grid[0] == list(TX_HEADING) and not {"amount", "total"} & {text.lower() for text in grid[0]}  # No heading is `amount` or `total`.
    assert grid[1:] == [[description, sold, proceeds, cost, gain] for _, description, sold, proceeds, cost, gain in TX_ROWS], grid
    assert grid[3][4] == "85.25" and grid[3][0] == "Box 2a Total capital gain distr."  # Box 2a is the grid's row 3.
    return layout


def pcheck_ln_grid(result):
    layout = native(result)
    assert [table.id for table in layout.tables] == ["page-1-layout-table-1"]
    [grid] = grids(result)
    assert grid[0] == list(LN_HEADING) and grid[1:] == [[date, description, *amounts] for _, date, description, *amounts in LN_ROWS], grid
    return layout


def pcheck_st_fault(result):
    layout = native(result)
    [grid] = [grid for grid in grids(result) if grid[0] == list(sf.HEADING5)]
    assert grid[1:] == [[row[1], row[2], row[3], row[4], row[5]] for row in sf.W_ROWS], grid
    return layout


PCHECKS = {"CF-GRID": pcheck_cf_grid, "CF-LABEL": pcheck_cf_label, "TX-1099": pcheck_tx_1099, "LN-GRID": pcheck_ln_grid, "ST-FAULT": pcheck_st_fault}


def row_line_ids(result, number=1):
    """The `{table.id}-row-{n}` line ids of the page's printed tables, in order (what the stubs cite)."""
    from home_manager.documents.layout_context import evidence_lines
    return [line.id for line in evidence_lines(result) if GRID_MARK in line.id]
