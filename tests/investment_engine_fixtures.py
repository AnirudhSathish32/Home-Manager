"""Synthetic PDF fixtures, stubs and expected values for the pdf-table-engine-investments contract (specs/pdf-table-engine-investments/test-contract.md "Fixtures").

Builders return `make_pdf` pages (positioned-item dicts, 10 pt Helvetica, page 612 x 792). Expected values are the contract's tables written out by hand below, never
computed from the code under test. Every page ends with the words-only footer `FOOTER` at (40, 40), so the reader never sends it to the vision model and no amount is
in it. A right-aligned amount's left x is its right edge minus its Helvetica width (`table_engine_fixtures.width`); the bill fixtures' `left`, `amounts_at` and
`heading` are reused. All statements are for 2026-10-31.

Names:
- `FIXTURES` maps a contract fixture name (IN-BROK, IN-BROK-WRAP, IN-401K, IN-BOND, IN-MULTI ...) to a builder of its pages; `NOT_NATIVE` lists the scanned one.
- `*_ROWS`, `*_ANCHORS` and the other upper-case literals without `EXP_` / `STUB_` are the engine-level facts the contract states (SL-01), as printed text.
- `EXP_*` values are the Record expectations (minor units, SL-04 and later) and `STUB_*` values are the reasoning model's answers as plain data (the contract's
  "Doubles"): nothing here needs a store. `holding_key` of a name is built by the test with `investments.holding_key`, never typed by hand.
- `label_and_amount_lines` and the P-check helpers recount from the saved words, independently of the reader (FR-185's accounting).
- `c_*` are the contract's C-checks against a record's rows (C-money, C-account, C-holdings, C-issues, C-checks); the record tests in SL-03 and later use them.
"""

import re

from bill_engine_fixtures import amounts_at, heading, left
from table_engine_fixtures import row_items, width  # noqa: F401  (`width` is re-exported for the tests' own geometry)

FOOTER = "This statement is for your records. Amounts are in US dollars."
PERIOD = "Statement Period 10/01/2026 - 10/31/2026"
SYMBOL_X, QTY, PRICE, VALUE, COST, GAIN, PCT = 190, 270, 330, 400, 460, 515, 585  # IN-BROK's columns: the left x of Symbol, then the right edges.
THIS, YTD = 440, 540  # The summary block's two columns.


def page_of(items):
    """A page: the items and the footer at (40, 40)."""
    return {"items": [*items, (40, 40, FOOTER)]}


def header(name="SYNTH BROKERAGE", key="Account Number XXXX-1111", period=PERIOD):
    return [(40, 780 - 12 * number, text) for number, text in enumerate([name, key, period]) if text]


# --- IN-BROK: the brokerage statement (one page, headed) ----------------------------------------------------------------------------------------------

BROK_SUMMARY = [("Beginning Value", "17,400.00", "15,000.00"), ("Deposits", "500.00", "2,500.00"), ("Withdrawals", "-200.00", "-700.00"),
                ("Dividends & Interest", "45.10", "310.55"), ("Fees", "-10.00", "-40.00"), ("Change in Value", "264.90", "929.45"),
                ("Ending Value", "18,000.00", "18,000.00")]
# (description, symbol, quantity, price, market value, cost basis, gain/loss, % of account)
BROK_HOLDINGS = [("SYNTH TOTAL MARKET ETF", "SYMX", "40", "250.00", "10,000.00", "8,000.00", "2,000.00", "55.6%"),
                 ("SYNTH BOND INDEX FUND", "SYBX", "152.347", "23.4567", "3,573.56", "3,600.00", "-26.44", "19.9%"),
                 ("SYNTH GROWTH CO", "SYGC", "25", "120.10", "3,002.50", "2,500.00", "502.50", "16.7%"),
                 ("Cash & Sweep", "", "", "", "1,423.94", "", "", "7.9%")]
BROK_HEAD = ("Description", "Symbol", "Quantity", "Price", "Market Value", "Cost Basis", "Gain/Loss", "% of Account")
ODD_HEAD = ("Holding", "Ticker", "Units", "Each", "Worth", "Paid", "Change", "Weight")


def summary_items(rows=None, edges=(THIS, YTD), heads=("This Period", "Year to Date"), top=712):
    """The summary block: its heading line at top + 16 (None prints none) and one line per row, 16 pt apart, from `top`."""
    found = row_items(top + 16, [(40, "Account Summary"), *[(edge, text, True) for edge, text in zip(edges, heads)]]) if heads else []
    for number, (label, *values) in enumerate(BROK_SUMMARY if rows is None else rows):
        found += amounts_at(top - 16 * number, label, *zip(edges, values))
    return found


def holding_line(y, row, columns=None, label_x=40):
    """One holding line: label at x 40, symbol at its left x, each value right-aligned at its column's edge (`columns`: edges for quantity, price, value, cost, gain, %,
    a None edge prints nothing)."""
    edges = columns or (QTY, PRICE, VALUE, COST, GAIN, PCT)
    label, symbol, *values = row
    return row_items(y, [(label_x, label), (SYMBOL_X, symbol), *[(edge, text, True) for edge, text in zip(edges, values) if edge]])


def holdings_items(rows=None, top=568, head=BROK_HEAD, columns=None, symbol_x=SYMBOL_X):
    """The holdings heading (at top + 16, None prints none) and rows 16 pt apart from `top`."""
    edges = columns or (QTY, PRICE, VALUE, COST, GAIN, PCT)
    found = []
    if head:
        found += row_items(top + 16, [(40, head[0]), (symbol_x, head[1]), *[(edge, text, True) for edge, text in zip(edges, head[2:]) if edge]])
    for number, row in enumerate(BROK_HOLDINGS if rows is None else rows):
        found += holding_line(top - 16 * number, row, columns)
    return found


def brok_items(summary=None, rows=None, head=BROK_HEAD, columns=None, total=("Total Account Value", "18,000.00"), total_y=496, extra=(), summary_heads=("This Period", "Year to Date"),
               summary_edges=(THIS, YTD), key="Account Number XXXX-1111"):
    found = header(key=key) + summary_items(summary, summary_edges, summary_heads) + holdings_items(rows, 568, head, columns)
    if total:
        found += amounts_at(total_y, total[0], (VALUE if not columns else columns[2], total[1]))
    return [*found, *extra]


def brok_pages(**changes):
    return [page_of(brok_items(**changes))]


def with_text(rows, index, **changes):
    """A copy of the holdings with fields of one row replaced (`value`, `cost`, `gain`, `pct`, `quantity`, `price`)."""
    names = ("label", "symbol", "quantity", "price", "value", "cost", "gain", "pct")
    row = dict(zip(names, rows[index]))
    row.update(changes)
    return [*rows[:index], tuple(row[name] for name in names), *rows[index + 1:]]


def odd_pages():
    """IN-BROK-ODD (SC-171 b): unknown heading words; the summary headings `Now` and `Since Jan` (no this-period word)."""
    return [page_of(brok_items(head=ODD_HEAD, summary_heads=("Now", "Since Jan")))]


def shares_pages():
    """IN-BROK-SHARES (CR1-2, FR-178): IN-BROK whose quantity column prints a unit word after the whole numbers (`40 shares`, `25 shares`), right-aligned like `152.347`."""
    rows = [(label, symbol, f"{quantity} shares" if quantity in ("40", "25") else quantity, *rest) for label, symbol, quantity, *rest in BROK_HOLDINGS]
    return [page_of(brok_items(rows=rows))]


def nohead_pages():
    """IN-BROK-NOHEAD (SC-171 c): no holdings heading; the price values at r 270 and the quantity values at r 330."""
    rows = [(label, symbol, price, quantity, value, cost, gain, pct) for label, symbol, quantity, price, value, cost, gain, pct in BROK_HOLDINGS]
    return [page_of(brok_items(rows=rows, head=None))]


def two_page_pages(repeat_heading=True):
    """IN-BROK-2P (SC-171 d): page 1 down to the SYBX row; page 2 repeats the institution line, then (i) the heading at 740 or (ii) none, SYGC, the sweep and the total."""
    first = header() + summary_items() + holdings_items(BROK_HOLDINGS[:2])
    second = [(40, 780, "SYNTH BROKERAGE")]
    if repeat_heading:
        second += row_items(740, [(40, BROK_HEAD[0]), (SYMBOL_X, BROK_HEAD[1]), *[(edge, text, True) for edge, text in zip((QTY, PRICE, VALUE, COST, GAIN, PCT), BROK_HEAD[2:])]])
    for number, row in enumerate(BROK_HOLDINGS[2:]):
        second += holding_line(724 - 16 * number, row)
    second += amounts_at(684, "Total Account Value", (VALUE, "18,000.00"))
    return [page_of(first), page_of(second)]


UNIT_EDGES = (265, 312, 380, 430, 488, 543, 610)  # IN-BROK-UNIT's right edges: quantity, price, market value, unit cost, cost basis, gain/loss, % of account.
UNIT_SUMMARY_EDGES = (THIS, 515)  # The summary block's columns: Year to Date moved from r 540 so it doesn't merge with the Gain/Loss column.
UNIT_HEAD = ("Description", "Symbol", "Quantity", "Price", "Market Value", "Unit Cost", "Cost Basis", "Gain/Loss", "% of Account")


def unit_pages():
    """IN-BROK-UNIT (SC-170 c): IN-BROK with a `Unit Cost` column at r 430 between Market Value and Cost Basis, every value and the column order the contract's. Positions-only
    deviation: the contract's r 265 / 320 / 380 / 430 / 460 / 515 / 585 put `8,000.00` over `200.00` (Cost Basis at r 460 starts left of Unit Cost's r 430 edge), the Price
    and Market Value heading words touch and the Gain/Loss and Year to Date columns share left edges, so the right edges are r 265 / 312 / 380 / 430 / 488 / 543 / 610 and
    the summary block's Year to Date column is at r 515 (not 540); the heading line, the Gain/Loss values and the summary are all kept."""
    rows = [("SYNTH TOTAL MARKET ETF", "SYMX", "40", "250.00", "10,000.00", "200.00", "8,000.00", "2,000.00", "55.6%"),
            ("SYNTH BOND INDEX FUND", "SYBX", "152.347", "23.4567", "3,573.56", "23.63", "3,600.00", "-26.44", "19.9%"),
            ("SYNTH GROWTH CO", "SYGC", "25", "120.10", "3,002.50", "100.00", "2,500.00", "502.50", "16.7%"),
            ("Cash & Sweep", "", "", "", "1,423.94", "", "", "", "7.9%")]
    found = header() + summary_items(edges=UNIT_SUMMARY_EDGES) + row_items(584, [(40, UNIT_HEAD[0]), (SYMBOL_X, UNIT_HEAD[1]), *[(edge, text, True) for edge, text in zip(UNIT_EDGES, UNIT_HEAD[2:])]])
    for number, row in enumerate(rows):
        found += row_items(568 - 16 * number, [(40, row[0]), (SYMBOL_X, row[1]), *[(edge, text, True) for edge, text in zip(UNIT_EDGES, row[2:]) if text]])
    return [page_of([*found, *amounts_at(496, "Total Account Value", (UNIT_EDGES[2], "18,000.00"))])]


def nogain_pages():
    """IN-BROK-NOGAIN (SC-170 d): no Gain/Loss column and no heading line."""
    rows = [(label, symbol, quantity, price, value, cost, "", pct) for label, symbol, quantity, price, value, cost, _, pct in BROK_HOLDINGS]
    return [page_of(brok_items(rows=rows, head=None))]


def signs_pages():
    """IN-BROK-SIGNS (SC-173 b): `Withdrawals 200.00` unsigned and `Fees (10.00)` in the this-period column."""
    rows = [list(row) for row in BROK_SUMMARY]
    rows[2][1], rows[4][1] = "200.00", "(10.00)"
    return [page_of(brok_items(summary=[tuple(row) for row in rows]))]


def ytd_first_pages():
    """IN-BROK-YTDFIRST (SC-173 c): `Year to Date` at r 440 and `This Period` at r 540, the values swapped."""
    return [page_of(brok_items(summary=[(label, ytd, this) for label, this, ytd in BROK_SUMMARY], summary_heads=("Year to Date", "This Period")))]


def one_column_pages():
    """IN-BROK-ONECOL (SC-173 d): the summary block with no heading line (the left-most column is this period)."""
    return [page_of(brok_items(summary_heads=None))]


def cash_pages(cash="1,423.94", twice=False):
    """IN-BROK-CASH (SC-177 a): no Cash & Sweep row; `Total Securities` 16,576.06 at 520, `Cash & Cash Equivalents` at 496, `Total Account Value` at 472.
    IN-BROK-CASH-TWICE (`twice`): IN-BROK plus `Cash & Cash Equivalents` 1,423.94 at 472 below `Total Account Value`. IN-BROK-CASH-SHORT: cash 1,400.00."""
    if twice:
        return [page_of(brok_items(extra=amounts_at(472, "Cash & Cash Equivalents", (VALUE, "1,423.94"))))]
    extra = amounts_at(520, "Total Securities", (VALUE, "16,576.06")) + amounts_at(496, "Cash & Cash Equivalents", (VALUE, cash)) + amounts_at(472, "Total Account Value", (VALUE, "18,000.00"))
    return [page_of(brok_items(rows=BROK_HOLDINGS[:3], total=None, extra=extra))]


def wrap_pages(section_total="3,573.56"):
    """IN-BROK-WRAP (SC-172): section titles `Equities`, `Mutual Funds`, `Cash & Equivalents`, their totals, and SYBX's name wrapped onto `ADMIRAL SHARES`."""
    found = header() + summary_items() + row_items(584, [(40, BROK_HEAD[0]), (SYMBOL_X, BROK_HEAD[1]), *[(edge, text, True) for edge, text in zip((QTY, PRICE, VALUE, COST, GAIN, PCT), BROK_HEAD[2:])]])
    found += left(568, "Equities") + holding_line(552, BROK_HOLDINGS[0]) + holding_line(536, BROK_HOLDINGS[2]) + amounts_at(520, "Total Equities", (VALUE, "13,002.50"))
    found += left(496, "Mutual Funds") + holding_line(480, BROK_HOLDINGS[1]) + left(468, "ADMIRAL SHARES") + amounts_at(452, "Total Mutual Funds", (VALUE, section_total))
    found += left(428, "Cash & Equivalents") + holding_line(412, BROK_HOLDINGS[3]) + amounts_at(388, "Total Account Value", (VALUE, "18,000.00"))
    return [page_of(found)]


def bad_pages():
    """IN-BROK-BAD (SC-178 a): `Ending Value 18,100.00 18,100.00` and `Total Account Value 18,100.00`."""
    summary = [*BROK_SUMMARY[:-1], ("Ending Value", "18,100.00", "18,100.00")]
    return [page_of(brok_items(summary=summary, total=("Total Account Value", "18,100.00")))]


def c1_pages():
    """IN-BROK-C1 (SC-178 b): SYGC prints `3,012.50 2,500.00 512.50` and Cash & Sweep `1,413.94`."""
    rows = with_text(with_text(BROK_HOLDINGS, 2, value="3,012.50", gain="512.50"), 3, value="1,413.94")
    return [page_of(brok_items(rows=rows))]


def two_end_pages():
    """IN-BROK-TWOEND (SC-178 c): `Total Account Value 18,100.00` only; the summary's Ending Value stays 18,000.00."""
    return [page_of(brok_items(total=("Total Account Value", "18,100.00")))]


def stray_pages():
    """IN-BROK-STRAY (SC-170 e): `Pending settlement` with `250.00` at r 605 (outside every column) at y 456, below the total."""
    return [page_of(brok_items(extra=row_items(456, [(40, "Pending settlement"), (605, "250.00", True)])))]


def activity_pages():
    """SC-179 step 4: IN-BROK plus an activity block below the holdings: `Activity` at 440, two dated lines at 424 and 408."""
    extra = left(440, "Activity") + amounts_at(424, "10/15/2026 Dividend SYBX", (VALUE, "45.10")) + amounts_at(408, "10/20/2026 Deposit", (VALUE, "500.00"))
    return [page_of(brok_items(extra=extra))]


def sold_pages():
    """IN-BROK-SOLD (SC-183): a reissued statement without SYGC, Cash & Sweep 4,426.44 (24.6%), the rows below moving up 16 pt."""
    rows = [BROK_HOLDINGS[0], BROK_HOLDINGS[1], ("Cash & Sweep", "", "", "", "4,426.44", "", "", "24.6%")]
    return [page_of(brok_items(rows=rows, total_y=480))]


def mixed_pages():
    """BOND-MIXED (SC-176 d): IN-BROK with a Treasury row at 520, its joined line at 508, the sweep at 492 and `Total Account Value 27,987.50` at 468."""
    summary = [(label, *values) for label, *values in BROK_SUMMARY]
    summary[1], summary[5], summary[6] = ("Deposits", "10,000.00", "12,000.00"), ("Change in Value", "752.40", "1,416.95"), ("Ending Value", "27,987.50", "27,987.50")
    shares = [("SYNTH TOTAL MARKET ETF", "SYMX", "40", "250.00", "10,000.00", "8,000.00", "2,000.00", "35.7%"),
              ("SYNTH BOND INDEX FUND", "SYBX", "152.347", "23.4567", "3,573.56", "3,600.00", "-26.44", "12.8%"),
              ("SYNTH GROWTH CO", "SYGC", "25", "120.10", "3,002.50", "2,500.00", "502.50", "10.7%")]
    found = header() + summary_items(summary) + holdings_items(shares)
    found += holding_line(520, ("US TREASURY NOTE", "", "10,000", "99.875", "9,987.50", "9,900.00", "87.50", "35.7%")) + left(508, "4.25% 08/15/2030 CUSIP 912828XY1")
    found += holding_line(492, ("Cash & Sweep", "", "", "", "1,423.94", "", "", "5.1%")) + amounts_at(468, "Total Account Value", (VALUE, "27,987.50"))
    return [page_of(found)]


def note_pages():
    """An added fixture (FR-178): IN-BROK with footnote marks joined to two amounts, `10,000.00*` and `1,423.94*`."""
    rows = with_text(with_text(BROK_HOLDINGS, 0, value="10,000.00*"), 3, value="1,423.94*")
    return [page_of(brok_items(rows=rows))]


# --- IN-401K: the plan statement (no symbols, a balance-by-source table) -------------------------------------------------------------------------------

K_UNITS, K_PRICE, K_BALANCE = 330, 400, 490
K_FUNDS = [("SYNTH 2050 TARGET FUND", "1,234.567", "10.12", "12,494.19"), ("SYNTH STABLE VALUE FUND", "2,000.000", "1.00", "2,000.00")]


def k_header(key="Account XXXX-3333"):
    return header("SYNTH RETIREMENT PLAN", key)


def k_funds(top=728, units=True, price="1.00"):
    """The funds table: heading at `top` (`Investment` x 40, `Units`, `Unit Price`, `Balance`), two rows and `Total 14,494.19`."""
    if units:
        found = row_items(top, [(40, "Investment"), (K_UNITS, "Units", True), (K_PRICE, "Unit Price", True), (K_BALANCE, "Balance", True)])
        for number, (label, units_text, price_text, value) in enumerate(K_FUNDS):
            found += row_items(top - 16 - 16 * number, [(40, label), (K_UNITS, units_text, True), (K_PRICE, price if number else price_text, True), (K_BALANCE, value, True)])
    else:
        found = row_items(top, [(40, "Investment"), (K_BALANCE, "Balance", True)])
        for number, (label, _, _, value) in enumerate(K_FUNDS):
            found += row_items(top - 16 - 16 * number, [(40, label), (K_BALANCE, value, True)])
    return found + amounts_at(top - 48, "Total", (K_BALANCE, "14,494.19"))


def k_source(top=652):
    """`Balance by Source` (title at `top`), two rows and a total of 14,494.19, in the same r 490 column on purpose (R1)."""
    return (left(top, "Balance by Source") + amounts_at(top - 16, "Employee Deferral", (K_BALANCE, "9,000.00")) + amounts_at(top - 32, "Employer Match", (K_BALANCE, "5,494.19"))
            + amounts_at(top - 48, "Total", (K_BALANCE, "14,494.19")))


def k_tail(top=580):
    return amounts_at(top, "Vested Balance", (K_BALANCE, "13,994.19")) + amounts_at(top - 16, "Ending Balance", (K_BALANCE, "14,494.19"))


def k401_pages(price="1.00"):
    """IN-401K (and 401K-4DP with price `1.0000`)."""
    return [page_of(k_header() + k_funds(price=price) + k_source() + k_tail())]


def k401_source_first_pages():
    """401K-SOURCE-FIRST (SC-174 b): the Balance by Source block at 728 - 680 and the funds table (heading 652) below it."""
    return [page_of(k_header() + k_source(728) + k_funds(652) + k_tail(560))]


def k401_nounits_pages():
    """401K-NOUNITS (SC-174 c, d): the funds table headed `Investment` and `Balance` only."""
    return [page_of(k_header() + k_funds(units=False) + k_source() + k_tail())]


def twin_pages():
    """IN-TWIN (SC-171 e): no heading; two columns (r 400, r 520) that both add up to the ending balance."""
    found = k_header("Account XXXX-5555")
    found += row_items(712, [(40, "SYNTH FUND A"), (400, "5,100.00", True), (520, "5,000.00", True)])
    found += row_items(696, [(40, "SYNTH FUND B"), (400, "1,900.00", True), (520, "2,000.00", True)])
    return [page_of(found + amounts_at(664, "Ending Balance", (520, "7,000.00")))]


# --- IN-BOND: Treasuries and CDs priced per 100 --------------------------------------------------------------------------------------------------------

BOND_ROWS = [("US TREASURY NOTE 4.25% 08/15/2030 912828XY1", "10,000", "99.875", "9,987.50"), ("SYNTH BANK CD 4.50% 03/31/2027", "5,000", "100.00", "5,000.00"),
             ("Money Market Sweep", "", "", "512.50")]


def bond_pages():
    found = header("SYNTH FIXED INCOME", "Account Number XXXX-4444")
    found += row_items(728, [(40, "Description"), (380, "Quantity", True), (440, "Price", True), (520, "Market Value", True)])
    for number, (label, quantity, price, value) in enumerate(BOND_ROWS):
        found += row_items(712 - 16 * number, [(40, label), (380, quantity, True), (440, price, True), (520, value, True)])
    found += amounts_at(656, "Total Holdings", (520, "15,500.00")) + amounts_at(640, "Accrued Interest", (520, "125.00")) + amounts_at(624, "Total Account Value", (520, "15,625.00"))
    return [page_of(found)]


# --- IN-MULTI: two accounts in one file -----------------------------------------------------------------------------------------------------------------

def multi_pages(unsure=False, no_second_total=False, same_key=False, cover_total=False):
    """IN-MULTI. `unsure` prints `Linked Account Number XXXX-1111` on page 3 (IN-MULTI-UNSURE); `no_second_total` leaves page 3's total out (SC-182 (i)); `same_key`
    prints page 3's key as XXXX-1111 (SC-182 (ii)); `cover_total` prints the household total as `Total Account Value` (IN-MULTI-COVER, CR1-1)."""
    first = [(40, 780, "SYNTH BROKERAGE"), (40, 768, PERIOD), (40, 740, "Household Summary")]
    first += amounts_at(724, "Account XXXX-1111 Individual", (520, "18,000.00")) + amounts_at(708, "Account XXXX-2222 Roth IRA", (520, "5,250.00")) + amounts_at(692, "Total Account Value" if cover_total else "Total", (520, "23,250.00"))
    second = [(40, 780, "SYNTH BROKERAGE"), (40, 768, "Account Number XXXX-1111 Individual"), (40, 756, PERIOD)] + holdings_items(BROK_HOLDINGS, 712)
    second += amounts_at(640, "Total Account Value", (VALUE, "18,000.00"))
    key = "Account Number XXXX-1111 Roth IRA" if same_key else "Account Number XXXX-2222 Roth IRA"
    third = [(40, 780, "SYNTH BROKERAGE"), (40, 768, key), (40, 756, PERIOD)] + holdings_items([("SYNTH S&P 500 INDEX", "SYSP", "10", "525.00", "5,250.00", "", "", "100.0%")], 712)
    if not no_second_total:
        third += amounts_at(688, "Total Account Value", (VALUE, "5,250.00"))
    if unsure:
        third += left(600, "Linked Account Number XXXX-1111")
    return [page_of(first), page_of(second), page_of(third)]


KWD_FRACTIONS = [("SYNTH FRACTION ONE", "SYF1", "0.125", "10.05", "1.26", "", "", ""), ("SYNTH FRACTION TWO", "SYF2", "0.375", "10.05", "3.77", "", "", ""),
                 ("SYNTH FRACTION THREE", "SYF3", "0.625", "10.05", "6.28", "", "", "")]


def multi_currency_pages(usd_first=False):
    """IN-MULTI-KWD (CR1-4, A4): IN-MULTI whose first account prints KWD and whose second prints USD with no holdings heading, its prices to the cent and its values rounded to the
    cent (0.125 x 10.05 = 1.25625 prints as 1.26). Read in the home currency KWD (a thousandth), the second account's products would not agree; read in USD they do.
    `usd_first` (IN-MULTI-KWD-FIRST, CR2-1): the USD account is the first part, and the cover prints `Household reporting currency KWD`, so the first part's own lines (cover
    included) print two codes while the account's own pages print one."""
    first = [(40, 780, "SYNTH BROKERAGE"), (40, 768, PERIOD), (40, 740, "Household Summary")]
    if usd_first:
        first += [(40, 670, "Household reporting currency KWD")]
        first += amounts_at(724, "Account XXXX-2222 Roth IRA", (520, "11.31")) + amounts_at(708, "Account XXXX-1111 Individual", (520, "18,000.00")) + amounts_at(692, "Total", (520, "18,011.31"))
    else:
        first += amounts_at(724, "Account XXXX-1111 Individual", (520, "18,000.00")) + amounts_at(708, "Account XXXX-2222 Roth IRA", (520, "11.31")) + amounts_at(692, "Total", (520, "18,011.31"))
    second = [(40, 780, "SYNTH BROKERAGE"), (40, 768, "Account Number XXXX-1111 Individual"), (40, 756, PERIOD), (40, 744, "All amounts in KWD")] + holdings_items(BROK_HOLDINGS, 712)
    second += amounts_at(640, "Total Account Value", (VALUE, "18,000.00"))
    third = [(40, 780, "SYNTH BROKERAGE"), (40, 768, "Account Number XXXX-2222 Roth IRA"), (40, 756, PERIOD), (40, 744, "All amounts in USD")]
    third += holdings_items(KWD_FRACTIONS, 712, head=None) + amounts_at(656, "Total Account Value", (VALUE, "11.31"))
    return [page_of(first), page_of(third), page_of(second)] if usd_first else [page_of(first), page_of(second), page_of(third)]


# --- IN-FLAT: holdings printed as prose; SCAN-BROK ------------------------------------------------------------------------------------------------------

def flat_pages():
    found = header()
    found += left(728, "You held 40 shares of SYNTH TOTAL MARKET ETF worth $10,000.00 at the end of the period.")
    found += left(712, "You also held 100 shares of SYNTH GROWTH CO worth $2,500.00.") + left(696, "Your account was worth $12,500.00 on October 31.")
    return [page_of(found)]


def scan_pages():
    """SCAN-BROK: one image-only page (the vision stub transcribes `SCAN_LINES`)."""
    return [None]


SCAN_LINES = ["SYNTH BROKERAGE", "Account Number XXXX-1111", "Statement Period 10/01/2026 - 10/31/2026", "SYNTH TOTAL MARKET ETF SYMX 40 250.00 10,000.00 8,000.00 2,000.00",
              "SYNTH BOND INDEX FUND SYBX 152.347 23.4567 3,573.56 3,600.00 -26.44", "SYNTH GROWTH CO SYGC 25 120.10 3,002.50 2,500.00 502.50",
              "Cash & Sweep 1,423.94", "Total Account Value 18,000.00"]

FIXTURES = {
    "IN-BROK": brok_pages, "IN-BROK-ODD": odd_pages, "IN-BROK-NOHEAD": nohead_pages, "IN-BROK-SHARES": shares_pages, "IN-BROK-2P-HEAD": two_page_pages, "IN-BROK-2P-NOHEAD": lambda: two_page_pages(False),
    "IN-BROK-UNIT": unit_pages, "IN-BROK-NOGAIN": nogain_pages, "IN-BROK-SIGNS": signs_pages, "IN-BROK-YTDFIRST": ytd_first_pages, "IN-BROK-ONECOL": one_column_pages,
    "IN-BROK-CASH": cash_pages, "IN-BROK-CASH-TWICE": lambda: cash_pages(twice=True), "IN-BROK-CASH-SHORT": lambda: cash_pages("1,400.00"),
    "IN-BROK-WRAP": wrap_pages, "WRAP-BADSEC": lambda: wrap_pages("3,537.56"), "IN-BROK-BAD": bad_pages, "IN-BROK-C1": c1_pages, "IN-BROK-TWOEND": two_end_pages,
    "IN-BROK-STRAY": stray_pages, "IN-BROK-ACTIVITY": activity_pages, "IN-BROK-SOLD": sold_pages, "BOND-MIXED": mixed_pages, "IN-BROK-NOTES": note_pages,
    "IN-401K": k401_pages, "401K-4DP": lambda: k401_pages("1.0000"), "401K-SOURCE-FIRST": k401_source_first_pages, "401K-NOUNITS": k401_nounits_pages, "IN-TWIN": twin_pages,
    "IN-BOND": bond_pages, "IN-MULTI": multi_pages, "IN-MULTI-UNSURE": lambda: multi_pages(unsure=True), "MULTI-NO-TOTAL": lambda: multi_pages(no_second_total=True),
    "MULTI-SAME-KEY": lambda: multi_pages(same_key=True), "IN-MULTI-COVER": lambda: multi_pages(cover_total=True), "IN-MULTI-KWD": multi_currency_pages, "IN-MULTI-KWD-FIRST": lambda: multi_currency_pages(usd_first=True), "IN-FLAT": flat_pages, "SCAN-BROK": scan_pages,
}
NOT_NATIVE = ("SCAN-BROK",)


# --- Engine-level facts (SL-01): what the reader finds, as printed text ----------------------------------------------------------------------------------

# Per row: label, symbol, then the printed text in each amount column left to right ("" where none): quantity, price, market value, cost basis, gain.
BROK_ROWS = [("SYNTH TOTAL MARKET ETF", "SYMX", ["40", "250.00", "10,000.00", "8,000.00", "2,000.00"]),
             ("SYNTH BOND INDEX FUND", "SYBX", ["152.347", "23.4567", "3,573.56", "3,600.00", "-26.44"]),
             ("SYNTH GROWTH CO", "SYGC", ["25", "120.10", "3,002.50", "2,500.00", "502.50"]),
             ("Cash & Sweep", None, ["", "", "1,423.94", "", ""])]
BROK_EDGES = [QTY, PRICE, VALUE, COST, GAIN]  # The five amount columns' right edges.
# Per anchor in reading order: kind, then the printed text of each of its tokens left to right.
BROK_ANCHORS = [("beginning_value", ["17,400.00", "15,000.00"]), ("flow", ["500.00", "2,500.00"]), ("flow", ["-200.00", "-700.00"]), ("flow", ["45.10", "310.55"]),
                ("flow", ["-10.00", "-40.00"]), ("change_in_value", ["264.90", "929.45"]), ("ending_value", ["18,000.00", "18,000.00"]), ("ending_value", ["18,000.00"])]
BROK_DIRECTIONS = ["in", "out", "in", "out"]  # The four flows (FR-184): deposits, withdrawals, dividends & interest, fees.
K401_ROWS = [("SYNTH 2050 TARGET FUND", None, ["1,234.567", "10.12", "12,494.19"]), ("SYNTH STABLE VALUE FUND", None, ["2,000.000", "1.00", "2,000.00"])]
K401_ANCHORS = [("holdings_total", ["14,494.19"]), ("other_total", ["14,494.19"]), ("information", ["13,994.19"]), ("ending_value", ["14,494.19"])]
BOND_ENGINE_ROWS = [("US TREASURY NOTE 4.25% 08/15/2030 912828XY1", None, ["10,000", "99.875", "9,987.50"]), ("SYNTH BANK CD 4.50% 03/31/2027", None, ["5,000", "100.00", "5,000.00"]),
                    ("Money Market Sweep", None, ["", "", "512.50"])]
BOND_ANCHORS = [("holdings_total", ["15,500.00"]), ("accrued_interest", ["125.00"]), ("ending_value", ["15,625.00"])]
MULTI_HOUSEHOLD = [("Account XXXX-1111 Individual", ["18,000.00"]), ("Account XXXX-2222 Roth IRA", ["5,250.00"])]
LABEL_TEXT = ("4.25%", "4.50%", "08/15/2030", "03/31/2027", "912828XY1")  # IN-BOND's label tokens: no cell, no amount (SC-176 a).


# --- Record expectations (SL-04 and later): minor units, written once ------------------------------------------------------------------------------------

# (name, class, identifier, value, quantity, price, price text, cost basis)
EXP_BROK = {"tail": "|1111|USD", "value": 1800000, "checks": 5,
            "holdings": [("SYNTH TOTAL MARKET ETF", "etf", "SYMX", 1000000, "40", 25000, None, 800000),
                         ("SYNTH BOND INDEX FUND", "mutual_fund", "SYBX", 357356, "152.347", 2346, "23.4567", 360000),
                         ("SYNTH GROWTH CO", "stock", "SYGC", 300250, "25", 12010, None, 250000),
                         ("Cash & Sweep", "cash", None, 142394, None, None, None, None)]}
EXP_401K = {"tail": "|3333|USD", "value": 1449419, "checks": 4,
            "holdings": [("SYNTH 2050 TARGET FUND", "target_date", None, 1249419, "1,234.567", 1012, None, None),
                         ("SYNTH STABLE VALUE FUND", "other", None, 200000, "2,000.000", 100, None, None)]}
EXP_BOND = {"tail": "|4444|USD", "value": 1562500, "checks": 4,
            "holdings": [("US Treasury Note", "treasury_note", "912828XY1", 998750, "10,000", 9988, "99.875", None),
                         ("Synth Bank CD", "cd", None, 500000, "5,000", 10000, None, None), ("Money Market Sweep", "money_market", None, 51250, None, None, None, None)]}
EXP_MULTI = [{"tail": "|1111|USD", "value": 1800000, "checks": 5, "holdings": EXP_BROK["holdings"]},
             {"tail": "|2222|USD", "value": 525000, "checks": 3, "holdings": [("SYNTH S&P 500 INDEX", "etf", "SYSP", 525000, "10", 52500, None, None)]}]
EXP_FLAT = {"tail": "|1111|USD", "value": 1250000, "checks": 1,
            "holdings": [("SYNTH TOTAL MARKET ETF", "etf", None, 1000000, "40", None, None, None), ("SYNTH GROWTH CO", "stock", None, 250000, "100", None, None, None)]}
SPLIT_NOTE_FACTS = ("split", "2 accounts")


# --- The reasoning model's answers as plain data (the contract's "Doubles") --------------------------------------------------------------------------------

# A stub holding: description, identifier, class, rate, maturity, the numbers it gives (quantity, price, amount, cost basis) and the line text it cites (a prefix of the
# printed line). A test turns these into `InvestmentLine` replies once it has the evidence line ids.
STUB_SUMMARY = {"institution": "SYNTH BROKERAGE", "account_name": "Brokerage", "reference": "1111", "period_end": "2026-10-31", "ending": "18,000.00", "cites": "Total Account Value",
                "currency": "USD"}
STUB_BROK = [("SYNTH TOTAL MARKET ETF", "SYMX", "etf", None, None, ("40", "250.00", "10,000.00", "8,000.00"), "SYNTH TOTAL MARKET ETF"),
             ("SYNTH BOND INDEX FUND", "SYBX", "mutual_fund", None, None, ("152.347", "23.4567", "3,573.56", "3,600.00"), "SYNTH BOND INDEX FUND"),
             ("SYNTH GROWTH CO", "SYGC", "stock", None, None, ("25", "120.10", "3,002.50", "2,500.00"), "SYNTH GROWTH CO"),
             ("Cash & Sweep", None, "cash", None, None, (None, None, "1,423.94", None), "Cash & Sweep")]
STUB_BROK_WRONG = [("SYNTH TOTAL MARKET ETF", "SYMX", "etf", None, None, ("41", "251.00", "10,100.00", "8,100.00"), "SYNTH TOTAL MARKET ETF"),
                   ("SYNTH BOND INDEX FUND", "SYBX", "mutual_fund", None, None, ("150.000", "23.00", "3,500.00", "3,700.00"), "SYNTH BOND INDEX FUND"),
                   ("SYNTH GROWTH CO", "SYGC", "stock", None, None, ("26", "121.00", "3,100.00", "2,600.00"), "SYNTH GROWTH CO"),
                   ("Cash & Sweep", None, "cash", None, None, (None, None, "1,400.00", None), "Cash & Sweep")]
STUB_BROK_WRONG_ENDING = "18,500.00"
STUB_401K = [("SYNTH 2050 TARGET FUND", None, "target_date", None, None, ("1,000.000", "10.00", "12,000.00", None), "SYNTH 2050 TARGET FUND"),
             ("SYNTH STABLE VALUE FUND", None, "other", None, None, ("2,100.000", "1.10", "2,310.00", None), "SYNTH STABLE VALUE FUND")]
STUB_BOND = [("US Treasury Note", "912828XY1", "treasury_note", "4.25%", "2030-08-15", ("10,000", "99.87", "9,987.00", None), "US TREASURY NOTE"),
             ("Synth Bank CD", None, "cd", "4.50%", "2027-03-31", ("5,000", None, "5,001.00", None), "SYNTH BANK CD"),
             ("Money Market Sweep", None, "money_market", None, None, (None, None, "500.00", None), "Money Market Sweep")]
STUB_FLAT = [("SYNTH TOTAL MARKET ETF", None, "etf", None, None, ("40", None, "10,000.00", None), "You held 40 shares"),
             ("SYNTH GROWTH CO", None, "stock", None, None, ("100", None, "2,500.00", None), "You also held 100 shares")]
STUB_MULTI_SECOND = {"institution": "SYNTH BROKERAGE", "account_name": "Roth IRA", "reference": "2222", "ending": "5,250.00", "cites": "Total Account Value",
                     "holdings": [("SYNTH S&P 500 INDEX", "SYSP", "etf", None, None, ("11", "520.00", "5,720.00", None), "SYNTH S&P 500 INDEX")]}


# --- P-checks and FR-185's accounting, recounted from the saved words ------------------------------------------------------------------------------------

AMOUNT_WORD = re.compile(r"[-(]?\$?\d[\d,]*(?:\.\d+)?\)?")


def label_and_amount_lines(rows_of_words, size):
    """The page's label-and-amount lines, recounted from the saved words (FR-185): each visual row whose first run (words closer than 1.5 font sizes) holds a word of
    letters and that prints an amount or whole number (never a percentage or a date, a footnote mark after it ignored) in a later run. `rows_of_words` are lists of (text, left, right)."""
    found = []
    for index, words in enumerate(rows_of_words):
        runs, current = [], []
        for word in words:
            if current and word[1] - current[-1][2] > size * 1.5:
                runs.append(current)
                current = []
            current.append(word)
        if current:
            runs.append(current)
        first = runs[0] if runs else []
        if first and any(re.search(r"[A-Za-z]", word[0]) for word in first) and any(AMOUNT_WORD.fullmatch(word[0].rstrip("*†‡")) for run in runs[1:] for word in run):
            found.append(index)
    return found


def amount_edges(rows_of_words, near):
    """The right edges of the page's amount words printed within 0.5 pt of `near` (a column's edge)."""
    return [word[2] for words in rows_of_words for word in words if AMOUNT_WORD.fullmatch(word[0]) and abs(word[2] - near) <= 3.0]


# --- The C-checks against a record's rows (SL-03 and later) -----------------------------------------------------------------------------------------------

def c_money(connection):
    """C-money: every value written is an integer (or null); quantity and the printed price text are text (or null)."""
    bad = connection.execute(
        "SELECT id FROM investment_valuations WHERE typeof(value_minor) != 'integer' OR typeof(price_minor) NOT IN ('integer','null') "
        "OR typeof(cost_basis_minor) NOT IN ('integer','null') OR typeof(quantity) NOT IN ('text','null') OR typeof(price_text) NOT IN ('text','null')").fetchall()
    assert bad == [], bad


def c_account(connection, tail, value, as_of="2026-10-31"):
    """C-account: one account whose key ends with `tail`, its statement value row for the date, always waiting (`proposed`). Returns the account id."""
    accounts = connection.execute("SELECT id FROM investment_accounts WHERE account_key LIKE ?", (f"%{tail}",)).fetchall()
    assert len(accounts) == 1, accounts
    row = connection.execute("SELECT value_minor, source, review_status FROM investment_valuations WHERE account_id = ? AND holding_id IS NULL AND as_of = ?",
                             (accounts[0][0], as_of)).fetchone()
    assert tuple(row) == (value, "statement", "proposed"), tuple(row)
    return accounts[0][0]


def c_holdings(connection, account_id, expected, as_of="2026-10-31"):
    """C-holdings: the account's statement holding values for the date equal the expected set exactly: (name, class, identifier, value, quantity, price, price text, cost
    basis), the EXP_* tuples. The price text is what is stored beside `price_minor` (None when the printed price was whole minor units)."""
    rows = connection.execute(
        "SELECT h.name, h.instrument_class, h.identifier, v.value_minor, v.quantity, v.price_minor, v.price_text, v.cost_basis_minor FROM investment_valuations v "
        "JOIN holdings h ON h.id = v.holding_id WHERE v.account_id = ? AND v.as_of = ? AND v.source = 'statement'", (account_id, as_of)).fetchall()
    assert sorted((tuple(row) for row in rows), key=repr) == sorted((tuple(row) for row in expected), key=repr)


def c_issues(issues, expected):
    """C-issues: the account value's issue list equals `expected`; an entry that is a tuple of facts is matched by substrings."""
    assert len(issues) == len(expected), issues
    for found, wanted in zip(issues, expected):
        assert all(fact in found for fact in wanted) if isinstance(wanted, tuple) else found == wanted, (found, wanted)


def c_checks(normalized, count):
    """C-checks: the record's `cross_checks` counts as the contract's G3 reading."""
    assert normalized["cross_checks"] == count, normalized["cross_checks"]


__all__ = ["FIXTURES", "NOT_NATIVE", "row_items", "heading", "left", "amounts_at"]
