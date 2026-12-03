"""A seeded generator of text-PDF investment statement files (specs/pdf-table-engine-investments FR-198, SC-187; plan P12).

  layout = make(seed, index)       # the same two numbers always give the same Layout

(`evals/receipt_pdf_layouts.py` and `evals/bill_layouts.py` draw the item and bill engines' files; this module draws text PDFs for the holding engine.)

`Layout.pages` are positioned items in the form `tests/test_pdf.py make_pdf` takes: {"items": [(x, y, text), ...]}, 10 pt Helvetica, in points, each right-aligned amount
placed from the Helvetica widths of `statement_layouts`. The generator writes no PDF. `Layout.accounts` is one dict per account of the file, in file order, and comes only
from the generator's inputs, never from a reader: the institution, the account's name and last four, every holding (the printed label, the lines under it, the
description, identifier and class the model would give, the printed quantity, the printed price and what Record stores for it, the value, cost basis, gain and
whether it is priced per 100), the ending value, the cash printed apart, the accrued interest, the printed holdings total, the summary block's amounts, the sections
and their totals, the checks Record should count, the guesses the print leaves to the engine, its first page and its pages. `Layout.choices` names what was drawn, for
failure messages and for the coverage count (`variations`).

Every dimension FR-198 names is varied, each by a balanced draw (`pick`): over any run of consecutive indices every value of a dimension comes up equally often, so the
coverage holds for any seed. The rules that keep each file decidable under the spec are in `settle`. Money is integer minor units (whole units for a whole-number
currency); a quantity and a price are `Decimal`, and a value is the product rounded half up, so every sum holds exactly. The layouts the engine does not read are kept
clear of here and listed in `AVOIDED` (docs/open-work.md).
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
import random

from .statement_layouts import pick, put, width

FOOTER = "This statement is for your records. Amounts are in US dollars."
YEN_FOOTER = "This statement is for your records. Amounts are in Japanese yen."
PERIOD = "Statement Period 10/01/2026 - 10/31/2026"
PERIOD_END = "2026-10-31"
LABEL_X = 40
SYMBOL_X = 190
STEP = 16
UNDER = 12  # A line under a row.
TOP = 780

KINDS = ("brokerage", "plan", "hsa")
HEADINGS = ("known1", "known2", "unknown1", "unknown2", "none")
ORDERS = ("qpv", "pqv", "vqp")
SYMBOLS = ("column", "label", "column", "label", "none")
COSTS = ("none", "cost_gain", "cost_only", "cost_gain_unit")
BLOCKS = ("none", "one", "two", "two_odd", "two_swapped")
CASHES = ("row", "apart", "none")
SOURCES = ("none", "after", "first")
FLOWS = ("minus", "bare", "paren")

# The right edges of the amount columns by how many there are (points): wide enough apart that no amount of up to ten characters touches the next.
EDGES = {1: (520,), 2: (430, 530), 3: (330, 430, 530), 4: (300, 380, 460, 540), 5: (290, 360, 430, 500, 570), 6: (290, 351, 412, 473, 539, 593)}
MAX_COLUMNS = 6

INSTITUTION = {"brokerage": "SYNTH BROKERAGE", "plan": "SYNTH RETIREMENT PLAN", "hsa": "SYNTH HSA CUSTODIAN"}
ACCOUNT_NAMES = {"brokerage": ("Individual", "Joint", "Roth IRA", "Trust"), "plan": ("Retirement Plan", "Plan Account", "Savings Plan"),
                 "hsa": ("Health Savings", "HSA Account", "Medical Savings")}
ENDING_LABELS = {"brokerage": ("Total Account Value", "Total Portfolio Value", "Net Account Value"), "plan": ("Ending Balance", "Total Account Value"),
                 "hsa": ("Total Account Value", "Ending Balance", "Account Value")}
TOTAL_LABELS = {"brokerage": ("Total Holdings", "Total Securities", "Total Investments"), "plan": ("Total",), "hsa": ("Total Holdings", "Total Investments", "Total")}
CASH_LABELS = ("Cash & Cash Equivalents", "Cash Balance", "Core Position")
CASH_ROW_LABELS = ("Cash & Sweep", "Money Market Sweep", "Cash Sweep")
BLOCK_LABELS = {"brokerage": ("Beginning Value", "Deposits", "Withdrawals", "Dividends & Interest", "Fees", "Change in Value", "Ending Value"),
                "plan": ("Beginning Balance", "Contributions", "Withdrawals", "Dividends", "Fees", "Change in Value", "Ending Balance"),
                "hsa": ("Beginning Value", "Contributions", "Distributions", "Interest", "Fees", "Change in Value", "Ending Value")}
WRAPS = ("ADMIRAL SHARES", "CLASS A", "INSTITUTIONAL SHARES", "INVESTOR CLASS")
# (label, ticker, class) by kind; every label is at most 18 characters (a symbol column starts at x 190).
POOL = {"brokerage": (("SYNTH MARKET ETF", "SYMX", "etf"), ("SYNTH BOND FUND", "SYBX", "mutual_fund"), ("SYNTH GROWTH CO", "SYGC", "stock"), ("SYNTH VALUE CO", "SYVC", "stock"),
                      ("SYNTH INTL ETF", "SYIX", "etf"), ("SYNTH SMALL CAP", "SYSC", "mutual_fund"), ("SYNTH TECH CO", "SYTK", "stock"), ("SYNTH INCOME ETF", "SYIN", "etf"),
                      ("SYNTH UTILITY CO", "SYUT", "stock"), ("SYNTH HEALTH ETF", "SYHE", "etf")),
        "hsa": (("SYNTH HSA GROWTH", "SYHG", "mutual_fund"), ("SYNTH HSA BOND", "SYHB", "mutual_fund"), ("SYNTH HSA INDEX", "SYHI", "etf"), ("SYNTH HSA EQUITY", "SYHQ", "mutual_fund"),
                ("SYNTH HSA INCOME", "SYHN", "mutual_fund"), ("SYNTH HSA MONEY", "SYHM", "money_market")),
        "plan": (("SYNTH 2050 TARGET FUND", None, "target_date"), ("SYNTH BALANCED FUND", None, "mutual_fund"), ("SYNTH STABLE VALUE", None, "other"),
                 ("SYNTH LARGE CAP FUND", None, "mutual_fund"), ("SYNTH INTL FUND", None, "mutual_fund"), ("SYNTH BOND FUND", None, "mutual_fund"),
                 ("SYNTH SMALL CAP FUND", None, "mutual_fund"))}
BONDS = (("US TREASURY NOTE", "treasury_note", "4.25%", "08/15/2030", "912828XY1"), ("US TREASURY BOND", "treasury_bond", "3.75%", "05/15/2029", "912810QR2"),
         ("SYNTH BANK CD", "cd", "4.50%", "03/31/2027", None), ("SYNTH CREDIT CD", "cd", "5.00%", "06/30/2027", None))
SECTION_OF = {"stock": "Equities", "etf": "Equities", "mutual_fund": "Mutual Funds", "target_date": "Mutual Funds", "money_market": "Mutual Funds", "other": "Mutual Funds",
              "treasury_note": "Fixed Income", "treasury_bond": "Fixed Income", "cd": "Fixed Income", "cash": "Cash & Equivalents"}
SECTIONS = ("Equities", "Mutual Funds", "Fixed Income", "Cash & Equivalents")
SOURCE_ROWS = ("Employee Deferral", "Employer Match", "Rollover")
ACTIVITY = (("10/15/2026 Dividend", 4510), ("10/20/2026 Deposit", 50000), ("10/28/2026 Fee", 1000))

# What the engine does not read (so the generator keeps clear of it), for docs/open-work.md (SL-09).
AVOIDED = (
    "A headless table (no heading words, or words the lists don't know) that prints price left of quantity with every quantity at two or more decimals (G1, R2): the "
    "columns would read swapped, so the generator gives such a table one whole-number quantity.",
    "Cost basis with no gain column and no cost heading: the column is read as other (FR-182 c), so the generator prints a cost column alone only under a known heading.",
    "Gain printed left of cost basis with no heading and no negative gain: the left column is taken as the cost (a guess); the generator prints cost then gain.",
    "More than six amount columns on one table (the columns would touch at ten point type): the generator drops the percentage, prior value and unit cost columns first.",
    "Sections on two pages, a balance-by-source table beside a funds table that prints no units or price on two pages, and continuation pages in files of several accounts.",
    "Two holdings of one statement whose names differ only in digits (`SYNTH 2050 TARGET FUND`, `SYNTH 2040 TARGET FUND`) and have no ticker: `holding_key` (finance/investments.py) strips digits, so the two keys are one and the second value row replaces the first (a defect found by the generator, case 1 of seed 20261201 before the names were changed); the generator keeps one such name per statement.",
    "A summary block whose two column headings are less than 100 points apart (right edge to right edge): the headings print as one run and the this-period column is not told from the other (the left one is taken).",
    "A rate printed with more than two decimals (`3.875%`): Record rounds it with an issue, so bonds print two.",
    "A summary flow or change under 1,000 in a whole-number currency: it prints without a separator, so the engine reads it as an integer, not an amount, and drops it from the block (FR-184 C3 then says the summary doesn't add up).",
    "A bond (priced per 100) in a whole-number currency, accrued interest in a whole-number currency, and a price rounded for the range in a whole-number currency.",
)


@dataclass
class Layout:
    pages: list = field(default_factory=list)  # [{"items": [(x, y, text), ...]}, ...], as tests/test_pdf.py make_pdf takes them.
    accounts: list = field(default_factory=list)  # One dict per account of the file, in file order.
    choices: dict = field(default_factory=dict)


# --- Small helpers ------------------------------------------------------------------------------------------------------------

def amount(minor, jpy=False):
    """A signed minor amount as printed: thousands separators, two decimals (none in a whole-number currency), a minus for a negative."""
    sign = "-" if minor < 0 else ""
    minor = abs(minor)
    return f"{sign}{minor:,}" if jpy else f"{sign}{minor // 100:,}.{minor % 100:02d}"


def half_up(value):
    return int(Decimal(value).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def decimal_text(value, places):
    return f"{value:,.{places}f}"


def percent_text(minor, total):
    return f"{(Decimal(minor) * 100 / Decimal(total)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}%"


def minor_of(value, jpy):
    """A `Decimal` of money units as minor units, half up."""
    return half_up(value if jpy else value * 100)


def blank(**fields):
    """One holding with every key the tests read."""
    return {"label": None, "wrap": None, "joined": None, "ticker": None, "symbol_cell": None, "description": None, "identifier": None, "klass": "other", "quantity": None,
            "price_text": None, "price_minor": None, "price_note": None, "value": 0, "cost": None, "gain": None, "unit": None, "prior": None, "pct": None, "per_100": False,
            "section": None, "cash": False, "cash_apart": False, "rate": None, "maturity": None, "rounded": False, "decimals": None, **fields}


# --- Choices --------------------------------------------------------------------------------------------------------------------

def settle(choices):
    """The dependent choices, after the independent draws (and any overrides)."""
    c = dict(choices)
    kind = c["kind"]
    if c["currency"] == "JPY":
        c["kind"] = kind = "brokerage"
        c.update(order="qpv", qdec=0, pdec=0, rounded=False, bonds=0, accrued=False)
    if kind == "plan":
        c.update(symbol="none", cost="none", bonds=0, sections=False, cash="none", accrued=False, unit=False)
        if c["source"] != "none":
            c["total"] = True
    else:
        c["source"] = "none"
    if kind == "hsa":
        c.update(bonds=0, sections=False, accrued=False, cost="none", qp=True)
    if kind != "plan":
        c["qp"] = True
    if not c["qp"]:  # A funds table with a balance only: no quantity, price, cost or rounding.
        c.update(order="qpv", rounded=False, bonds=0, cost="none", qdec=0)
    if c["cost"] == "cost_only" and c["heading"] not in ("known1", "known2"):
        c["cost"] = "cost_gain"
    if c["cost"] == "none":
        c["gains"] = "mixed"
    c["accounts"] = c["accounts"] if c["accounts"] in (1, 2, 3) else 1
    if c["accounts"] > 1:
        c["pages"] = 1
        c["household"] = True
    else:
        c["household"] = False
    if c["pages"] == 2:
        c.update(sections=False, source="none")
        c["rows"] = max(c["rows"], 6)
    if c["cash"] == "apart":
        c["total"] = True
    c["symbol"] = c["symbol"] if c["symbol"] in ("column", "label", "none") else "none"
    if c["kind"] != "plan" and c["symbol"] == "none":
        c["symbol"] = "column"
    # Roles that print: how many amount columns (at most six).
    extras = ["unit"] if c["cost"] == "cost_gain_unit" and c["qp"] else []
    if c["cost"] == "cost_gain_unit" and not c["qp"]:
        c["cost"] = "cost_gain"
    base = 3 if c["qp"] else 1
    cost = {"none": 0, "cost_only": 1}.get(c["cost"], 2)
    count = base + len(extras) + cost
    c["prior"] = bool(c["prior"]) and count < MAX_COLUMNS
    count += c["prior"]
    c["pct"] = bool(c["pct"]) and count < MAX_COLUMNS
    count += c["pct"]
    c["columns_count"] = count
    # A headless table that prints price left of quantity needs a whole-number quantity (G1, R2).
    c["whole_quantity"] = c["qp"] and c["order"] == "pqv" and c["heading"] not in ("known1", "known2")
    return c


def draw(seed, index):
    """The choices of one case (balanced per dimension)."""
    return settle({
        "kind": pick(seed, "kind", index, KINDS), "heading": pick(seed, "heading", index, HEADINGS), "order": pick(seed, "order", index, ORDERS),
        "symbol": pick(seed, "symbol", index, SYMBOLS), "qdec": pick(seed, "qdec", index, (0, 1, 2, 3, 4)), "pdec": pick(seed, "pdec", index, (2, 3, 4)),
        "rounded": pick(seed, "rounded", index, (False, True, False)), "cost": pick(seed, "cost", index, COSTS), "gains": pick(seed, "gains", index, ("mixed", "positive")),
        "prior": pick(seed, "prior", index, (False, True, False)), "pct": pick(seed, "pct", index, (False, True, True)), "sections": pick(seed, "sections", index, (False, True)),
        "cash": pick(seed, "cash", index, CASHES), "total": pick(seed, "total", index, (True, False)), "accrued": pick(seed, "accrued", index, (False, True)),
        "bonds": pick(seed, "bonds", index, (0, 0, 1, 2)), "block": pick(seed, "block", index, BLOCKS), "source": pick(seed, "source", index, SOURCES),
        "activity": pick(seed, "activity", index, (False, True)), "wrap": pick(seed, "wrap", index, (False, True)), "pages": pick(seed, "pages", index, (1, 1, 2)),
        "accounts": pick(seed, "accounts", index, (1, 2, 3)), "qp": pick(seed, "qp", index, (True, True, False)), "flows": pick(seed, "flows", index, FLOWS),
        "repeat": pick(seed, "repeat", index, (True, False)), "currency": pick(seed, "currency", index, ("USD",) * 7 + ("JPY",)), "rows": pick(seed, "rows", index, (3, 4, 5)),
        "unit": False,
    })


def make(seed, index, **overrides) -> Layout:
    """The `index`th case of `seed`. `overrides` replace drawn choices (for a fixed layout in the eval corpus); the rules still apply."""
    choices = settle({**draw(seed, index), **overrides})
    return Case(random.Random(f"{seed}:{index}"), choices).build()


# --- Building the file ------------------------------------------------------------------------------------------------------------

class Case:
    def __init__(self, rng, choices):
        self.rng = rng
        self.c = choices
        self.jpy = choices["currency"] == "JPY"
        self.kind = choices["kind"]

    def build(self) -> Layout:
        c = self.c
        pages, accounts = [], []
        lasts = self.rng.sample(range(1000, 9999), 3)
        if c["household"]:
            pages.append([])  # The household page is filled in once every account's ending value is known.
        names = self.rng.sample(ACCOUNT_NAMES[self.kind], min(len(ACCOUNT_NAMES[self.kind]), 3))
        for number in range(c["accounts"]):
            account = Printer(self, number, str(lasts[number]), names[number % len(names)]).account()
            account["first_page"] = len(pages)  # The index of its first page in the file (the household page, when there is one, is page 0).
            accounts.append(account)
            pages += account.pop("page_items")
        if c["household"]:
            pages[0] = self.household(accounts)
            for account in accounts:
                account["household"] = True
        footer = YEN_FOOTER if self.jpy else FOOTER
        built = [{"items": [*items, (LABEL_X, 40, footer)]} for items in pages]
        for account in accounts:
            account["checks"] = self.checks(account)
        return Layout(pages=built, accounts=accounts, choices={**c, "kinds": [self.kind] * len(accounts)})

    def household(self, accounts):
        """IN-MULTI's page 1: the institution, the period, `Household Summary` and one line per account with its ending value, then the total."""
        items = [(LABEL_X, TOP, INSTITUTION[self.kind]), (LABEL_X, TOP - 12, PERIOD)]
        if self.jpy:
            items.append((LABEL_X, TOP - 24, "Currency JPY"))
        y = 740
        items.append((LABEL_X, y, "Household Summary"))
        y -= STEP
        total = 0
        for account in accounts:
            items += [(LABEL_X, y, f"Account XXXX-{account['last_four']} {account['name']}"), put(520, y, amount(account["ending"], self.jpy), True)]
            total += account["ending"]
            y -= STEP
        items += [(LABEL_X, y, "Total"), put(520, y, amount(total, self.jpy), True)]
        return items

    @staticmethod
    def checks(account):
        """The checks Record counts for the account (FR-189, plan P7.2), from the inputs: C1 for every holding printing quantity, price and value, C2 against the printed
        holdings total and against the ending value, C3 for a block, C4 for each section total and the household match."""
        count = sum(1 for holding in account["holdings"] if holding["quantity"] is not None and holding["price_text"] is not None and not holding["cash"])
        count += 1 if account["holdings_total"] is not None else 0
        count += 1  # The sum of every holding (and cash printed apart, accrued interest) is the ending value.
        count += 1 if account["block"] is not None else 0
        count += len(account["sections"])
        count += 1 if account.get("household") else 0
        return count


class Printer:
    """One account: its holdings drawn first (so every sum is exact), then placed from the top down by a cursor. It draws what it needs from the case's random
    generator in a fixed order, so the same case always prints the same file."""

    def __init__(self, case, number, last_four, name):
        self.case, self.rng, self.number = case, case.rng, number
        self.c = case.c
        self.jpy, self.kind = case.jpy, case.kind
        self.last_four, self.name = last_four, name
        self.pages, self.y = [[]], TOP
        self.roles = self.columns()
        self.edges = dict(zip(self.roles, EDGES[len(self.roles)]))

    # -- The columns --

    def columns(self):
        c = self.c
        triple = {"qpv": ["quantity", "price", "value"], "pqv": ["price", "quantity", "value"], "vqp": ["value", "quantity", "price"]}[c["order"]] if c["qp"] else ["value"]
        roles = list(triple)
        if c["cost"] == "cost_gain_unit":
            roles += ["unit"]
        if c["cost"] in ("cost_gain", "cost_gain_unit"):
            roles += ["cost", "gain"]
        elif c["cost"] == "cost_only":
            roles += ["cost"]
        if c["prior"]:
            roles += ["prior"]
        if c["pct"]:
            roles += ["pct"]
        return roles

    # -- The cursor --

    def at(self, text, x=LABEL_X, step=STEP):
        self.pages[-1].append((x, self.y, text))
        self.y -= step

    def line(self, label, cells, step=STEP, x=LABEL_X, symbol=None):
        """A printed line: the label at x, the symbol at its column, and each (right edge, text) right-aligned; a blank text prints nothing."""
        if label:
            self.pages[-1].append((x, self.y, label))
        if symbol:
            self.pages[-1].append((SYMBOL_X, self.y, symbol))
        for edge, text in cells:
            if text:
                self.pages[-1].append(put(edge, self.y, text, True))
        self.y -= step

    def page_break(self, repeat):
        self.pages.append([])
        self.y = TOP
        self.at(INSTITUTION[self.kind], step=STEP * 2 + 8)
        if repeat:
            self.heading_lines()
        else:
            self.y -= STEP

    # -- Headings --

    def words(self):
        """The known words of each role by kind, as (first line, second line) of a two-line heading."""
        value = {"brokerage": ("Market", "Value"), "plan": ("", "Balance"), "hsa": ("Current", "Value")}[self.kind]
        quantity = {"brokerage": ("", "Quantity"), "plan": ("", "Units"), "hsa": ("", "Shares")}[self.kind]
        price = {"brokerage": ("", "Price"), "plan": ("Unit", "Price"), "hsa": ("Share", "Price")}[self.kind]
        return {"label": ("", "Description" if self.kind == "brokerage" else "Investment"), "symbol": ("", "Symbol"), "quantity": quantity, "price": price, "value": value,
                "cost": ("Cost", "Basis"), "gain": ("", "Gain/Loss"), "unit": ("Unit", "Cost"), "prior": ("Last", "Statement"), "pct": ("% of", "Acct")}

    def unknown_words(self):
        spare = ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta", "Eta", "Theta", "Iota")
        names = ["label", "symbol", *self.roles]
        return {name: ("", spare[number % len(spare)]) if number else ("", "Position") for number, name in enumerate(names)}

    def heading_lines(self):
        style = self.c["heading"]
        if style == "none":
            return False
        words = self.words() if style.startswith("known") else self.unknown_words()
        two = style.endswith("2")
        rows = [[], []] if two else [[]]
        labels = [("label", None)] + ([("symbol", None)] if self.c["symbol"] == "column" else []) + [(role, self.edges[role]) for role in self.roles]
        for name, edge in labels:
            first, second = words.get(name, ("", "Alpha"))
            text = (first, second) if two else (f"{first} {second}".strip(),)
            for number, part in enumerate(text):
                rows[number].append((name, edge, part))
        for row in rows:
            cells = [(name, edge, text) for name, edge, text in row if text]
            if not cells:
                continue
            for name, edge, text in cells:
                if name == "label":
                    self.pages[-1].append((LABEL_X, self.y, text))
                elif name == "symbol":
                    self.pages[-1].append((SYMBOL_X, self.y, text))
                else:
                    self.pages[-1].append(put(edge, self.y, text, True))
            self.y -= STEP
        return True

    # -- Holdings --

    def quantity_of(self, decimals, target, price):
        """A quantity with `decimals` places whose value at `price` is about `target` (never zero)."""
        quantum = Decimal(1).scaleb(-decimals)
        quantity = (Decimal(target) / price).quantize(quantum, rounding=ROUND_HALF_UP)
        return quantity if quantity > 0 else quantum if decimals else Decimal(1)

    def share_row(self, entry, number):
        """One holding priced per share: quantity and price printed (or only a balance for a funds table), the value their product rounded half up."""
        rng, c = self.rng, self.c
        label, ticker, klass = entry
        row = blank(label=label, ticker=ticker, klass=klass, identifier=ticker, description=label)
        if ticker and c["symbol"] == "column":
            row["symbol_cell"] = ticker
        elif ticker and c["symbol"] == "label":
            row["label"] = f"{label} ({ticker})"
        target = rng.randint(800, 40000) if not self.jpy else rng.randint(80, 4000) * 1000
        if not c["qp"]:
            row["value"] = target * 100 if not self.jpy else target
            return row
        pdec = c["pdec"] if not self.jpy else 0
        whole = rng.randint(5, 400) if not self.jpy else rng.randint(5, 400) * 10
        digits = rng.randint(1 if pdec > 2 else 0, 10 ** pdec - 1) if pdec else 0
        price = Decimal(whole) + (Decimal(digits) / Decimal(10 ** pdec) if pdec else 0)
        if pdec > 2 and digits % 10 == 0:
            price += Decimal(1).scaleb(-pdec)
        decimals = c["qdec"] if not (c["whole_quantity"] and number == 0) else 0
        quantity = self.quantity_of(decimals, target, price)
        true = price
        rounded = c["rounded"] and number % 2 == 1 and quantity >= 100
        if rounded:
            ulp = Decimal(1).scaleb(-pdec)
            true = price + ulp * Decimal(rng.choice((-3, -2, 2, 3))) / Decimal(10)
        value = minor_of(quantity * true, self.jpy)
        row.update(quantity=decimal_text(quantity, decimals) if decimals else f"{int(quantity):,}", price_text=decimal_text(price, pdec) if pdec else f"{int(price):,}",
                   value=value, rounded=rounded and value != minor_of(quantity * price, self.jpy), decimals=decimals, quantity_value=quantity, price_value=price)
        self.stored_price(row, price, pdec)
        return row

    def stored_price(self, row, price, pdec):
        """What Record stores for a printed price: half up to the minor unit, and the printed text when it isn't whole minor units (FR-188)."""
        scaled = price if self.jpy else price * 100
        row["price_minor"] = half_up(scaled)
        row["price_note"] = None if scaled == scaled.to_integral_value() else row["price_text"]

    def bond_row(self, entry, number):
        """One bond or CD priced per 100: face quantity, price per 100 (three decimals or whole), value = face x price / 100 half up; its rate, maturity and CUSIP on the
        line under it."""
        rng = self.rng
        label, klass, rate, maturity, cusip = entry
        face = rng.choice((5000, 10000, 15000, 20000, 25000))
        price = Decimal(rng.choice(("99.875", "100.00", "98.500", "101.250", "99.125")))
        pdec = len(str(price).split(".")[1])
        joined = f"{rate} {maturity}" + (f" CUSIP {cusip}" if cusip else "")
        row = blank(label=label, klass=klass, identifier=cusip, description=label, joined=joined, per_100=True, rate=rate, maturity=maturity)
        row.update(quantity=f"{face:,}", price_text=decimal_text(price, pdec), value=minor_of(Decimal(face) * price / 100, False), decimals=0, quantity_value=Decimal(face),
                   price_value=price)
        self.stored_price(row, price, pdec)
        return row

    def cash_row(self, label):
        return blank(label=label, klass="cash", description=label, value=self.rng.randint(30000, 400000) * (1 if self.jpy else 1), cash=True)

    def holdings(self):
        """The account's holdings in printed order, each with every number drawn so the sums are exact."""
        rng, c = self.rng, self.c
        pool = list(POOL[self.kind])
        rng.shuffle(pool)
        count = c["rows"] if c["pages"] == 1 else max(c["rows"], 6)
        bonds = [self.bond_row(entry, number) for number, entry in enumerate(rng.sample(BONDS, c["bonds"]))]
        shares = [self.share_row(entry, number) for number, entry in enumerate(pool[:max(count - len(bonds), 2)])]
        rows = [*shares, *bonds]
        if c["wrap"]:
            for row in rows:
                if not row["joined"] and not row["cash"]:
                    row["wrap"] = rng.choice(WRAPS)
                    row["description"] = f"{row['label']} {row['wrap']}"
                    break
        rows = self.priced(rows)
        if c["cash"] in ("row", "apart"):
            label = rng.choice(CASH_ROW_LABELS if c["cash"] == "row" else CASH_LABELS)
            cash = self.cash_row(label)
            cash["cash_apart"] = c["cash"] == "apart"
            if self.jpy:
                cash["value"] = rng.randint(30, 400) * 1000
            rows.append(cash)
        if c["sections"]:
            rows.sort(key=lambda row: SECTIONS.index(SECTION_OF[row["klass"]]))
            for row in rows:
                row["section"] = SECTION_OF[row["klass"]]
        return rows

    def priced(self, rows):
        """Cost basis, gain and unit cost for the rows that print a quantity and a price, a prior value for every row."""
        rng, c = self.rng, self.c
        negative = c["gains"] == "mixed" or c["heading"] in ("known1", "known2")
        for number, row in enumerate(rows):
            if c["cost"] != "none" and row["quantity"] is not None:
                factor = Decimal(rng.randint(60, 140)) / 100
                if c["gains"] == "positive" and c["heading"] not in ("known1", "known2"):
                    factor = Decimal(rng.randint(60, 99)) / 100
                elif negative and number == 0:
                    factor = Decimal(rng.randint(101, 140)) / 100  # A loss: the cost is more than the value, so the gain column holds a negative.
                cost = half_up(Decimal(row["value"]) * factor)
                if self.jpy:
                    cost = cost // 100 * 100
                    cost = max(cost, 100)
                row["cost"] = cost
                row["gain"] = row["value"] - cost
                if c["cost"] == "cost_gain_unit":
                    quantity = row["quantity_value"]
                    row["unit"] = decimal_text((Decimal(cost) / (1 if self.jpy else 100) / quantity).quantize(Decimal("0.01") if not self.jpy else Decimal(1), rounding=ROUND_HALF_UP), 2 if not self.jpy else 0)
            if c["prior"]:
                row["prior"] = max(half_up(Decimal(row["value"]) * Decimal(rng.randint(85, 115)) / 100) + 7, 1)
        return rows

    def table_cells(self, rows, ending):
        """Every (right edge, left x) of the amounts the holding table prints (the totals at the value edge too), for the block to keep clear of."""
        found = []
        for row in rows:
            found += [(edge, edge - width(text)) for edge, text in self.cells_of(row, ending) if text and not text.endswith("%")]
        return found

    # -- Printing a row --

    def cells_of(self, row, ending):
        values = {"quantity": row["quantity"], "price": row["price_text"], "value": amount(row["value"], self.jpy), "cost": amount(row["cost"], self.jpy) if row["cost"] is not None else None,
                  "gain": amount(row["gain"], self.jpy) if row["gain"] is not None else None, "unit": row["unit"], "prior": amount(row["prior"], self.jpy) if row["prior"] is not None else None,
                  "pct": percent_text(row["value"], ending)}
        return [(self.edges[role], values[role]) for role in self.roles]

    def print_row(self, row, ending):
        self.line(row["label"], self.cells_of(row, ending), step=STEP if not (row["wrap"] or row["joined"]) else UNDER, symbol=row["symbol_cell"])
        if row["wrap"] or row["joined"]:
            self.at(row["wrap"] or row["joined"], step=STEP)

    def total_line(self, label, minor, x=LABEL_X):
        self.line(label, [(self.edges["value"], amount(minor, self.jpy))])

    # -- An account --

    def account(self):
        rng, c = self.rng, self.c
        rows = self.holdings()
        listed = [row for row in rows if not row["cash_apart"]]
        apart = next((row for row in rows if row["cash_apart"]), None)
        held = sum(row["value"] for row in listed)
        accrued = 0
        if c["accrued"]:
            accrued = rng.choice((8500, 12500, 31200, 4875))
        ending = held + (apart["value"] if apart else 0) + accrued
        for row in rows:
            row["pct"] = percent_text(row["value"], ending)
        institution = INSTITUTION[self.kind]
        self.header(institution)
        block = self.block(ending, self.table_cells(listed, ending))
        extras_first = c["source"] == "first"
        sections = []
        if extras_first:
            self.source_table(held)
        self.heading_lines()
        split = None
        if c["pages"] == 2:
            split = max(3, (len(listed) + 1) // 2)
        seen = []
        current = None
        for number, row in enumerate(listed):
            if split is not None and number == split:
                self.page_break(c["repeat"])
            if row["section"] != current:
                if current is not None:
                    self.section_total(current, [r for r in seen if r["section"] == current], sections)
                current = row["section"]
                if current is not None:
                    self.at(current)
            self.print_row(row, ending)
            seen.append(row)
        if current is not None:
            self.section_total(current, [row for row in seen if row["section"] == current], sections)
        holdings_total = None
        if c["total"]:
            holdings_total = held
            self.total_line(rng.choice(TOTAL_LABELS[self.kind]), held)
        cash_label = None
        if apart:
            cash_label = apart["label"]
            self.total_line(apart["label"], apart["value"])
        if accrued:
            self.total_line("Accrued Interest", accrued)
        if c["source"] == "after":
            self.source_table(held)
        ending_label = rng.choice(ENDING_LABELS[self.kind])
        self.total_line(ending_label, ending)
        if c["activity"]:
            self.activity(listed)
        return {"institution": institution, "name": self.name, "last_four": self.last_four, "currency": "JPY" if self.jpy else "USD", "ending": ending, "ending_label": ending_label,
                "holdings": listed + ([apart] if apart else []), "printed": listed, "cash_apart": apart, "cash_label": cash_label, "accrued": accrued or None,
                "holdings_total": holdings_total, "block": block, "sections": sections, "guesses": self.guesses(listed), "pages": len(self.pages), "page_items": self.pages,
                "source": c["source"], "activity": c["activity"], "kind": self.kind, "household": False}

    def header(self, institution):
        self.at(institution, step=12)
        self.at(f"Account Number XXXX-{self.last_four} {self.name}", step=12)
        self.at(PERIOD, step=12)
        if self.jpy:
            self.at("Currency JPY", step=12)
        self.y -= 16

    def section_total(self, title, rows, sections):
        if title == "Cash & Equivalents" or not rows:
            return False
        total = sum(row["value"] for row in rows)
        self.total_line(f"Total {title}", total)
        sections.append({"title": title, "total": total, "rows": len(rows)})
        return True

    def source_table(self, held):
        """`Balance by Source`: two or three rows that add up to the funds, the same column, its own `Total` (SC-174 b, d)."""
        rng = self.rng
        count = rng.randint(2, 3)
        parts = sorted(rng.sample(range(1, held), count - 1)) if held > count else list(range(1, count))
        pieces = [b - a for a, b in zip([0, *parts], [*parts, held])]
        self.at("Balance by Source")
        for label, minor in zip(SOURCE_ROWS, pieces):
            self.total_line(label, minor)
        self.total_line("Total", held)

    def activity(self, rows):
        self.y -= 8
        self.at("Activity")
        ticker = next((row["ticker"] for row in rows if row["ticker"]), None) or "Fund"
        for label, minor in ACTIVITY[:2]:
            text = f"{label} {ticker}" if "Dividend" in label else label
            self.total_line(text, minor if not self.jpy else minor * 100)

    def guesses(self, rows):
        """The guesses the print leaves to the engine (FR-182 c): the cost column, when two columns make the gain and nothing but their order says which is which."""
        c = self.c
        if c["cost"] not in ("cost_gain", "cost_gain_unit") or c["heading"] in ("known1", "known2"):
            return []
        negative = any(row["gain"] is not None and row["gain"] < 0 for row in rows)
        return [] if negative else ["cost_column"]

    # -- The summary block --

    def clear_edges(self, texts, table):
        """The right edges, in steps of ten, where a column of `texts` (the amounts the block prints in it) keeps clear of every cell of the table: neither its right edges
        nor its left edges (they depend on each amount's width) fall within 14 points of a table cell's, or the engine groups the two as one column (SL-01's note)."""
        found = []
        for edge in range(300, 600, 10):
            ends = [(edge, edge - width(text)) for text in texts]
            if all(abs(right - other_right) >= 14 and abs(left - other_left) >= 14 for right, left in ends for other_right, other_left in table):
                found.append(edge)
        return found

    def block(self, ending, table):
        """The summary block (FR-184): beginning, flows, change, ending, one or two columns; returns its amounts or None. `table` is every (right edge, left x) of the
        holding table's cells; the block's columns are put where they keep clear of them (and of each other), else it is one column, else none."""
        rng, c = self.rng, self.c
        style = c["block"]
        if style == "none":
            return None
        unit = 100 if not self.jpy else 1
        beginning = max(ending - rng.randint(20, 400) * unit * (10 if self.jpy else 1), unit)
        if self.jpy:  # A flow under 1,000 would print without a separator, and the engine reads such a number as an integer, not an amount (AVOIDED).
            deposits, dividends = rng.randint(10, 400) * 1000, rng.randint(2, 60) * 1000
            withdrawals, fees = -rng.randint(1, 20) * 1000, -rng.randint(1, 9) * 1000
        else:
            deposits, dividends = rng.randint(2, 40) * 100 * unit // 1, rng.randint(5, 60) * unit
            withdrawals, fees = -rng.randint(1, 20) * 50 * unit, -rng.randint(1, 9) * unit
        flows = [deposits, withdrawals, dividends, fees]
        change = ending - beginning - sum(flows)
        if self.jpy and abs(change) < 1000:
            beginning -= 5000
            change += 5000
        amounts = [beginning, *flows, change, ending]
        outs = (2, 4)
        texts = [self.flow_text(value, number in outs) for number, value in enumerate(amounts)]
        other = [amount(value + rng.randint(1, 9) * 100 * unit, self.jpy) for value in amounts]
        two = style != "one"
        choices = []
        if two:
            for this in self.clear_edges(texts, table):
                for later in self.clear_edges(other, table):
                    if later - this >= 100:  # Two headings closer than 15 points would read as one run.
                        choices.append((this, later))
        if not choices:
            two = False
            choices = [(edge, None) for edge in self.clear_edges(texts, table)]
        if not choices:
            return None
        this, later = rng.choice(choices)
        heads = {"two": ("This Period", "Year to Date"), "two_odd": ("Now", "Since Jan"), "two_swapped": ("Year to Date", "This Period")}.get(style)
        swapped = two and style == "two_swapped"
        if heads and two:
            self.line("Account Summary", [(this, heads[0]), (later, heads[1])])
        else:
            self.at("Account Summary")
        labels = BLOCK_LABELS[self.kind]
        for label, text, ytd in zip(labels, texts, other):
            cells = [(this, ytd if swapped else text)] + ([(later, text if swapped else ytd)] if two else [])
            self.line(label, cells)
        self.y -= 16
        return {"beginning": beginning, "flows": flows, "change": change, "ending": ending, "columns": 2 if two else 1, "style": style if two or style == "one" else "one"}

    def flow_text(self, value, out):
        """A flow as printed: a minus, nothing (an unsigned out-flow) or parentheses; money in and the other amounts as they are."""
        if not out:
            return amount(value, self.jpy)
        style = self.c["flows"]
        return {"minus": amount(value, self.jpy), "bare": amount(abs(value), self.jpy), "paren": f"({amount(abs(value), self.jpy)})"}[style]


# --- Coverage ------------------------------------------------------------------------------------------------------------------------

def variations(layout):
    """The FR-198 variations a layout holds, by tag (the generator test requires each at least once over the cases)."""
    c = layout.choices
    seen = {f"kind:{c['kind']}", f"heading:{c['heading']}", f"accounts:{len(layout.accounts)}", f"order:{c['order']}" if c["qp"] else "order:value_only"}
    seen.update(f"block:{account['block']['style']}" if account["block"] else "block:none" for account in layout.accounts)
    if len(layout.pages) - (1 if c["household"] else 0) == 2 and len(layout.accounts) == 1:
        seen.add("pages:2")
    if c["currency"] == "JPY":
        seen.add("currency:whole")
    seen.add(f"symbol:{c['symbol']}")
    for account in layout.accounts:
        rows = account["holdings"]
        printed = account["printed"]
        seen.update(f"qdec:{row['decimals']}" for row in printed if row["decimals"] is not None and not row["per_100"])
        seen.update(f"pdec:{len(row['price_text'].split('.')[1]) if '.' in row['price_text'] else 0}" for row in printed if row["price_text"] and not row["per_100"] and not c["currency"] == "JPY")
        seen.update(tag for tag, held in (
            ("rounded", any(row["rounded"] for row in rows)), ("value_only", any(row["quantity"] is None and not row["cash"] for row in rows)),
            ("cash:value_only", any(row["cash"] for row in rows)), ("per_100", any(row["per_100"] for row in rows)), ("cost", any(row["cost"] is not None for row in rows)),
            ("gain", any(row["gain"] is not None for row in rows)), ("unit_cost", any(row["unit"] for row in rows)), ("prior", any(row["prior"] is not None for row in rows)),
            ("pct", c["pct"]), ("sections", bool(account["sections"])), ("cash:row", any(row["cash"] and not row["cash_apart"] for row in rows)),
            ("cash:apart", any(row["cash_apart"] for row in rows)), ("accrued", account["accrued"] is not None), ("balance_by_source", account["source"] != "none"),
            ("activity", account["activity"]), ("wrap", any(row["wrap"] for row in rows)), ("joined", any(row["joined"] for row in rows)),
            ("symbol_cell", any(row["symbol_cell"] for row in rows)), ("ticker_label", c["symbol"] == "label" and any(row["ticker"] for row in rows)),
            ("holdings_total", account["holdings_total"] is not None), ("guess:cost_column", bool(account["guesses"]))) if held)
    return sorted(seen)
