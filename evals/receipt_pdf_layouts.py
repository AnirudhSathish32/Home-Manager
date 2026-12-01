"""A seeded generator of text-PDF receipt and invoice files (specs/pdf-table-engine-receipts FR-174, SC-166; plan P12).

  layout = make(seed, index)       # the same two numbers always give the same Layout

(`evals/receipt_layouts.py` draws receipt images; this module draws text PDFs for the item engine.)

`Layout.pages` are positioned items in the form `tests/test_pdf.py make_pdf` takes: {"items": [(x, y, text), ...]}, 10 pt Helvetica, in points, each
right-aligned amount placed from the Helvetica widths of `statement_layouts`. The generator writes no PDF. `Layout.documents` is one dict per receipt or invoice
of the file, in file order, and comes only from the generator's inputs, never from a reader: the merchant, every item (the printed label, the description the
model would give, its signed line total in minor units, the printed quantity and unit price, the code and mark, the weight line, whether it is money off, a
summary charge or a line total worked out), the summary amounts the print gives (subtotal, order discount, tax and its per-code lines, tip, gratuity, total),
how it was paid, the notes and guesses it should carry and the pages it takes. `Layout.choices` names what was drawn, for failure messages and for the coverage
count (`variations`).

Every dimension FR-174 names is varied, each by a balanced draw (`pick`): over any run of consecutive indices every value of a dimension comes up equally often,
so the coverage holds for any seed. The rules that keep each file decidable under the spec are in `settle`. Money is integer minor units, so every sum holds
exactly: a subtotal is the items' signed sum, a total is the subtotal plus the charge, tax, tip and gratuity less the order discount, a count, weight or volume line
makes its item's amount, and a quantity times a unit price is rounded half up to the line total.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
import random

from .statement_layouts import pick, put, width

FOOTER = "This receipt is for your records. Amounts are in US dollars."
INVOICE_FOOTER = "This invoice is for your records. Amounts are in US dollars."
YEN_FOOTER = "This receipt is for your records. Amounts are in Japanese yen."
LABEL_X = 40
SIDE_X = 60
WAS_X, QTY, UNIT, TOTAL = 290, 330, 420, 520  # The right edges of the amount columns (the total column is the page's right edge).
TOP = 780
STEP = 16  # Between item rows and summary lines.
UNDER = 12  # A line under a row.
MARK_GAP = 8

KINDS = ("pos", "online", "dining", "fuel", "invoice")
HEADINGS = ("known1", "known2", "unknown1", "unknown2", "none")
COLUMNS = ("total", "qty_price_total", "qty_price", "swap")  # An online order's item columns; the other kinds print one amount column.
MARKS = ("none", "apart", "joined")
COUNTS = ("none", "count", "weight", "both")
SIDES = ("none", "plain", "priced", "both")
OFFS = ("none", "minus", "trail", "paren", "label")
TAXES = ("none", "one", "coded")
TIPS = ("none", "tip", "gratuity")
TENDERS = ("none", "card", "cash")
PAYMENTS = ("paid", "unpaid", "partial")
INVOICES = (1, 2, 3)
RECEIPTS = (1, 1, 2)

KIND_OF = {"pos": "grocery", "online": "general", "dining": "dining", "fuel": "fuel", "invoice": None}
MERCHANTS = {"pos": ("SYNTH MART", "NORTHWIND GROCER", "SYNTH FOODS"), "online": ("SYNTH SHOP ONLINE", "NORTHWIND ONLINE"), "dining": ("SYNTH BURGER BAR", "SYNTH CAFE BISTRO"),
             "fuel": ("SYNTH FUEL", "NORTHWIND PETROL"), "invoice": ("ACME SUPPLY CO", "NORTHWIND SERVICES")}
NAMES = {"pos": (("RUFFLES", "Ruffles"), ("LITLE VEGET", "Little Veg"), ("WATER FILTER", "Water Filter"), ("OAT MILK", "Oat Milk"), ("SEA SALT", "Sea Salt"),
                 ("RYE BREAD", "Rye Bread"), ("PEANUT BUTTER", "Peanut Butter"), ("TOMATO SOUP", "Tomato Soup"), ("GREEN TEA", "Green Tea"),
                 ("BASIL PASTA", "Basil Pasta"), ("BATH TISSUE", "Bath Tissue"), ("RICE CRACKERS", "Rice Crackers")),
         "online": (("USB-C Cable 2m", "USB-C Cable 2m"), ("Wireless Mouse", "Wireless Mouse"), ("Desk Lamp", "Desk Lamp"), ("Phone Stand", "Phone Stand"),
                    ("Notebook Set", "Notebook Set"), ("Travel Mug", "Travel Mug"), ("Monitor Riser", "Monitor Riser")),
         "dining": (("Burger", "Burger"), ("Fries", "Fries"), ("Caesar Salad", "Caesar Salad"), ("Iced Tea", "Iced Tea"), ("Veggie Wrap", "Veggie Wrap"),
                    ("Fish Tacos", "Fish Tacos"), ("Brownie", "Brownie")),
         "fuel": (("CAR WASH", "Car Wash"), ("SNACK MIX", "Snack Mix"), ("WIPER FLUID", "Wiper Fluid"), ("TRAVEL MAP", "Travel Map")),
         "invoice": (("Widget A", "Widget A"), ("Install labor", "Install labor"), ("Design review", "Design review"), ("Support hour", "Support hour"),
                     ("Printing", "Printing"), ("Filing fee", "Filing fee"))}
PLAIN_SIDES = ("No onions", "Extra sauce", "Well done", "Light ice")
PRICED_SIDES = (("+ Cheese", 100), ("+ Bacon", 150), ("+ Avocado", 175))
OFF_LABELS = (("COUPON", "Coupon"), ("INSTANT SAVINGS", "Instant Savings"), ("PROMO", "Promo"))
CHARGES = {"pos": ("Bag Fee", "Service Fee"), "online": ("Shipping", "Handling", "Shipping & Handling"), "dining": ("Delivery Fee", "Service Fee"),
           "fuel": ("Service Fee",), "invoice": ("Shipping", "Handling")}
TAX_LABELS = ("Tax", "Sales Tax", "TAX")
TOTAL_LABELS = ("Total", "TOTAL", "Grand Total")
SUBTOTAL_LABELS = ("Subtotal", "SUBTOTAL", "Sub Total")
TAX_CODES = {"T": 775, "B": 400}  # Per-code tax rates in hundredths of a percent.
# The wording of each heading style: (one-line words) or (two lines of words), by the item columns the table prints.
HEADS = {"total": {"known1": ("Item", "Total"), "unknown1": ("Goods", "Zeta"), "known2": (("", "Line"), ("Item", "Total")), "unknown2": (("", "Alpha"), ("Goods", "Beta"))},
         "qty_price_total": {"known1": ("Item", "Qty", "Price", "Total"), "unknown1": ("Goods", "Alpha", "Beta", "Gamma"),
                             "known2": (("", "", "Unit", "Line"), ("Item", "Qty", "Price", "Total")), "unknown2": (("", "A", "B", "C"), ("Goods", "one", "two", "three"))},
         "qty_price": {"known1": ("Item", "Qty", "Price"), "unknown1": ("Goods", "Alpha", "Beta"), "known2": (("", "", "Unit"), ("Item", "Qty", "Price")),
                       "unknown2": (("", "A", "B"), ("Goods", "one", "two"))},
         "was": {"known1": ("Item", "Qty", "Was", "Price", "Total"), "unknown1": ("Goods", "Alpha", "Gamma", "Beta", "Delta"),
                 "known2": (("", "", "List", "Unit", "Line"), ("Item", "Qty", "Was", "Price", "Total")), "unknown2": (("", "A", "B", "C", "D"), ("Goods", "one", "two", "three", "four"))},
         "invoice": {"known1": ("Description", "Qty", "Unit Price", "Amount"), "unknown1": ("Goods", "Alpha", "Beta", "Gamma"),
                     "known2": (("", "", "Unit", ""), ("Description", "Qty", "Price", "Amount")), "unknown2": (("", "A", "B", "C"), ("Goods", "one", "two", "three"))}}


@dataclass
class Layout:
    pages: list = field(default_factory=list)  # [{"items": [(x, y, text), ...]}, ...], as tests/test_pdf.py make_pdf takes them.
    documents: list = field(default_factory=list)  # One dict per receipt or invoice of the file, in file order.
    choices: dict = field(default_factory=dict)


# --- Small helpers ------------------------------------------------------------------------------------------------------------

def plain(minor, jpy=False):
    """A positive amount as printed (and as a note writes it): no thousands separator, whole units for a whole-number currency."""
    return str(minor) if jpy else f"{minor // 100}.{minor % 100:02d}"


def product(quantity, rate):
    """quantity (tenths) × unit price (ten-thousandths of a dollar) in minor units, rounded half up: a cent is 1000 of the product's thousandths-of-a-ten-thousandth."""
    return (quantity * rate + 500) // 1000


def quantity_text(tenths):
    return str(tenths // 10) if tenths % 10 == 0 else f"{tenths // 10}.{tenths % 10}"


def rate_text(rate):
    """A unit price in ten-thousandths of a dollar as printed: two decimals when it is whole cents, else three."""
    cents, rest = divmod(rate, 100)
    return plain(cents) if rest == 0 else f"{rate // 10000}.{(rate % 10000) // 10:03d}"


def off_text(minor, style, jpy=False):
    """A money-off amount (minor, positive) as printed in this style."""
    text = plain(minor, jpy)
    return {"minus": f"-{text}", "trail": f"{text}-", "paren": f"({text})", "label": text}[style]


def blank(**fields):
    """One item with every key the tests read: a printed row (`row`) or a line the summary gives (a charge, an invoice's discount, shipping or tax)."""
    return {"label": None, "description": None, "minor": 0, "code": None, "mark": None, "quantity": None, "unit_minor": None, "unit_text": None, "unit_printed": None,
            "weight": None, "off": False, "charge": False, "worked": False, "row": True, "kind": "other", "under": [], "was": None, "plain": False, "cite": None, **fields}


def percent_of(minor, hundredths):
    """minor × a rate in hundredths of a percent, rounded half up."""
    return (minor * hundredths + 5000) // 10000


# --- Choices --------------------------------------------------------------------------------------------------------------------

def settle(choices):
    """The dependent choices, after the independent draws (and any overrides)."""
    c = dict(choices)
    if c["currency"] == "JPY":
        c["kind"] = "pos"
    kind = c["kind"]
    if kind == "invoice":
        c.update(receipts=1, columns="qty_price_total", codes=False, mark="none", counts="none", reference=False, savings=False, sides="none", off="none", tip="none",
                 tenders="none", pages=1, was=False, currency="USD", tax="one" if c["tax"] != "none" else "none", subtotal=True)
        return c
    c["invoices"] = 1
    c["payment"] = "paid"
    if kind != "online":
        c["columns"] = "total"
    if kind != "pos":
        c["reference"] = False
        c["savings"] = False
        c["counts"] = "none"
    if kind == "fuel":
        c["counts"] = "volume"
        c["codes"] = False
    if kind not in ("pos", "fuel"):
        c["mark"] = "none"
    if kind != "pos" and c["tax"] == "coded":
        c["tax"] = "one"
    if c["tax"] == "coded" and c["mark"] == "none":
        c["mark"] = "apart"
    if kind != "dining":
        c["sides"] = "none"
        c["tip"] = "none"
    if kind in ("dining", "fuel"):
        c["off"] = "none"
    if kind not in ("online",):
        c["discount"] = False
    if c["columns"] != "qty_price_total":
        c["was"] = False
    if c["columns"] == "qty_price":
        c["off"] = "none"  # A table with no line total column has no cell for a money-off amount.
    if c["columns"] == "swap":
        c["heading"] = "none"  # ONLINE-SWAP: the product rule decides which of price and quantity is which; no heading is printed.
    if kind != "online":
        c["rate"] = False
    if c["currency"] == "JPY":
        c.update(columns="total", counts="none", reference=False, was=False, off="none", tax="one", tip="none", sides="none", discount=False, charge=False, pages=1,
                 savings=False, receipts=1, mark="none" if c["mark"] == "joined" else c["mark"], rate=False)
    if c["charge"] or c["discount"] or c["tip"] != "none":
        c["subtotal"] = True  # A summary charge, an order discount and a tip are read between the printed subtotal and the total (OD-4).
    if c["tax"] == "none" or c["off"] != "none":
        c["subtotal"] = True  # Neither a receipt that prints no subtotal nor tax, nor one with money off and no subtotal (an exchange), can be cross-checked (today's rule).
    if c["receipts"] == 2:
        c["pages"] = 1
    return c


def draw(seed, index):
    """The choices of one case (balanced per dimension)."""
    return settle({
        "kind": pick(seed, "kind", index, KINDS), "heading": pick(seed, "heading", index, HEADINGS), "columns": pick(seed, "columns", index, COLUMNS),
        "codes": pick(seed, "codes", index, (False, True, False)), "mark": pick(seed, "mark", index, MARKS), "counts": pick(seed, "counts", index, COUNTS),
        "reference": pick(seed, "reference", index, (False, True)), "sides": pick(seed, "sides", index, SIDES), "off": pick(seed, "off", index, OFFS),
        "tax": pick(seed, "tax", index, TAXES), "tip": pick(seed, "tip", index, TIPS), "charge": pick(seed, "charge", index, (False, True)),
        "discount": pick(seed, "discount", index, (False, True)), "tenders": pick(seed, "tenders", index, TENDERS), "subtotal": pick(seed, "subtotal", index, (True, False)),
        "pages": pick(seed, "pages", index, (1, 1, 2)), "receipts": pick(seed, "receipts", index, RECEIPTS), "invoices": pick(seed, "invoices", index, INVOICES),
        "payment": pick(seed, "payment", index, PAYMENTS), "was": pick(seed, "was", index, (False, True)), "savings": pick(seed, "savings", index, (False, True)),
        "currency": pick(seed, "currency", index, ("USD",) * 7 + ("JPY",)), "rate": pick(seed, "rate", index, (False, True)),
    })


def make(seed, index, **overrides) -> Layout:
    """The `index`th case of `seed`. `overrides` replace drawn choices (for a fixed layout in the eval corpus); the rules still apply."""
    choices = settle({**draw(seed, index), **overrides})
    return Case(random.Random(f"{seed}:{index}"), choices).build()


# --- Building the file -------------------------------------------------------------------------------------------------------------

class Case:
    def __init__(self, rng, choices):
        self.rng = rng
        self.c = choices

    def build(self) -> Layout:
        c = self.c
        pages, documents = [], []
        for number in range(c["invoices"] if c["kind"] == "invoice" else c["receipts"]):
            kind = c["kind"] if number == 0 or c["kind"] == "invoice" else self.second_kind()
            doc = Printer(self, number, kind).document()
            doc["first_page"] = len(pages)
            documents.append(doc)
            pages += doc.pop("page_items")
        footer = INVOICE_FOOTER if c["kind"] == "invoice" else YEN_FOOTER if c["currency"] == "JPY" else FOOTER
        return Layout(pages=[{"items": [*items, (LABEL_X, 40, footer)]} for items in pages], documents=documents, choices={**c, "kinds": [doc["kind"] for doc in documents]})

    def second_kind(self):
        """The second receipt of a file: another kind, so a split of two unlike receipts is judged as well as two alike."""
        return self.rng.choice([kind for kind in ("pos", "online", "dining", "fuel") if kind != self.c["kind"]])


class Printer:
    """One receipt or invoice: items placed from the top down by a cursor, a page break where the case forces one. It draws what it needs from the case's random
    generator in a fixed order, so the same case always prints the same file."""

    def __init__(self, case, number, kind):
        self.rng, self.number = case.rng, number
        self.c = dict(case.c)
        if kind != self.c["kind"]:  # The second receipt of a file: a plain receipt of its own kind (the case's rules for that kind).
            self.c = settle({**self.c, "kind": kind, "receipts": 1, "pages": 1})
        self.kind = self.c["kind"]
        self.jpy = self.c["currency"] == "JPY"
        self.pages, self.y = [[]], TOP

    # -- The cursor --

    def money(self, minor):
        return plain(minor, self.jpy)

    def at(self, text, x=LABEL_X, step=STEP):
        self.pages[-1].append((x, self.y, text))
        self.y -= step

    def cells(self, label, *cells, x=LABEL_X, step=STEP, mark=None, joined=None):
        """A printed row: the label at x and the (right edge, text) cells right-aligned; a mark apart (past the last amount) or joined to the last amount."""
        if label:
            self.pages[-1].append((x, self.y, label))
        for number, (edge, text) in enumerate(cells):
            last = number == len(cells) - 1
            if last and joined:
                self.pages[-1].append((round(edge - width(text), 3), self.y, text + joined))
            elif last and text.endswith("-") and text[:-1].replace(".", "").isdigit():
                self.pages[-1].append((round(edge - width(text[:-1]), 3), self.y, text))  # `0.50-`: the digits end at the edge, the minus past it.
            else:
                self.pages[-1].append(put(edge, self.y, text, True))
            if last and mark:
                self.pages[-1].append((edge + MARK_GAP, self.y, mark))
        self.y -= step

    def under(self, text, amount=None, x=SIDE_X):
        """A line under a row, 12 pt below it, with an amount printed in the amount column when given; the next row is 16 pt below it."""
        self.y += STEP - UNDER
        self.cells(text, *([(TOTAL, amount)] if amount else []), x=x, step=STEP)

    def break_page(self):
        self.pages.append([])
        self.y = TOP
        self.at("Order continued")

    def heading(self, style):
        words = HEADS[style][self.c["heading"]] if self.c["heading"] != "none" else None
        if words is None:
            return
        edges = {"total": (TOTAL,), "qty_price_total": (QTY, UNIT, TOTAL), "qty_price": (UNIT, TOTAL), "was": (WAS_X, 360, 430, TOTAL), "invoice": (QTY, UNIT, TOTAL)}[style]
        for line in ((words,) if isinstance(words[0], str) else words):
            self.cells(line[0], *[(edge, text) for edge, text in zip(edges, line[1:]) if text])

    # -- The items --

    def goods(self, names):
        """The goods rows of a table with quantity and unit price columns, or of one amount column: the items and, for a table, the quantity and unit price each prints."""
        rng, c = self.rng, self.c
        items = []
        three = c["rate"] and self.kind == "online" and c["columns"] in ("qty_price_total", "swap")
        for number, (label, description) in enumerate(names):
            item = blank(label=label, description=description)
            if c["columns"] == "total":
                item["minor"] = rng.randint(99, 1999) if not self.jpy else rng.randint(80, 900)
            else:
                tenths = rng.choice((20, 30, 40) if number == 0 else (10, 10, 20, 30, 20, 40))  # A first row of quantity 1 would make the unit price and the line total alike.
                rate = rng.choice((799, 1599, 2499, 3999, 1249, 549, 1899)) * 100
                if three and number == 0:
                    tenths, rate = 20, 34590  # 2 × 3.459 = 6.918: a unit price printed with more decimals than cents.
                item["quantity"], item["unit_minor"], item["minor"] = quantity_text(tenths), (rate + 50) // 100, product(tenths, rate)
                item["unit_text"], item["unit_printed"] = rate_text(rate) if rate % 100 else None, rate_text(rate)
                item["worked"] = c["columns"] == "qty_price"
                if c["was"]:
                    item["was"] = plain(item["unit_minor"] + rng.choice((200, 450, 1000)))
            items.append(item)
        return items

    def row_cells(self, item, total_text):
        style = self.c["columns"]
        if style == "total":
            return [(TOTAL, total_text)]
        if item.get("plain"):
            return [(TOTAL, total_text)]
        qty, price = item["quantity"], item["unit_printed"]
        if self.c["was"]:
            return [(WAS_X, qty), (360, item["was"]), (430, price), (TOTAL, total_text)]
        return {"qty_price_total": [(QTY, qty), (UNIT, price), (TOTAL, total_text)], "swap": [(QTY, price), (UNIT, qty), (TOTAL, total_text)],
                "qty_price": [(UNIT, qty), (TOTAL, price)]}[style]

    def print_row(self, item):
        """One item row and what prints under it."""
        label = f"{item['code']} {item['label']}" if item["code"] else item["label"]
        item["cite"] = label
        style = self.c["off"] if item["off"] else None
        total = off_text(-item["minor"], style, self.jpy) if item["off"] else self.money(item["minor"])
        mark = item["mark"] if self.c["mark"] == "apart" else None
        joined = item["mark"] if self.c["mark"] == "joined" else None
        self.cells(label, *self.row_cells(item, total), x=item.get("x", LABEL_X), mark=mark, joined=joined)
        for text, amount in item["under"]:
            self.under(text, amount)

    def pos_items(self):
        rng, c = self.rng, self.c
        count = 5 if c["pages"] == 2 else rng.randint(3, 5)
        items = self.goods(rng.sample(NAMES["pos"], count))
        coded = c["tax"] == "coded"
        for item in items:
            item["mark"] = rng.choice(("T", "B")) if coded else rng.choice(("BF", "T", "N", "F")) if c["mark"] != "none" else None
            if c["codes"]:
                item["code"] = "".join(rng.choice("0123456789") for _ in range(rng.choice((4, 7, 9, 12, 13))))
        if c["counts"] in ("count", "both"):
            quantity, each = rng.randint(2, 9), rng.randint(99, 999)
            items[1].update(minor=quantity * each, quantity=str(quantity), unit_minor=each, unit_text=None, under=[(f"{quantity} @ {plain(each)} ea", None)])
        if c["counts"] in ("weight", "both"):
            weight, per = rng.randint(101, 999), rng.randint(49, 399)  # 2.31 lb @ 0.59/lb
            items[2].update(minor=(weight * per + 50) // 100, weight=(f"{weight // 100}.{weight % 100:02d}", "lb", plain(per)),
                            under=[(f"{weight // 100}.{weight % 100:02d} lb @ {plain(per)}/lb", None)])
        if c["reference"]:
            items[-1]["under"].append(("Regular Price", plain(items[-1]["minor"] + rng.randint(100, 400))))
        return items

    def online_items(self):
        rng = self.rng
        count = 4 if self.c["pages"] == 2 else rng.randint(3, 4)
        return self.goods(rng.sample(NAMES["online"], count))

    def dining_items(self):
        rng, c = self.rng, self.c
        items = self.goods(rng.sample(NAMES["dining"], 4 if c["pages"] == 2 else rng.randint(2, 4)))
        extra = []
        for number, item in enumerate(items):
            extra.append(item)
            if number == 0 and c["sides"] in ("plain", "both"):
                item["under"] = [(rng.choice(PLAIN_SIDES), None)]
            if number == 1 and c["sides"] in ("priced", "both"):
                label, minor = rng.choice(PRICED_SIDES)
                extra.append(blank(label=label, description=label, minor=minor, x=SIDE_X, plain=True))
        return extra

    def fuel_items(self):
        rng = self.rng
        gallons, price = rng.randint(2000, 19999), rng.randint(2799, 4599)  # thousandths: 12.345 gal @ 3.499
        fuel = self.goods([("UNLEADED", "Unleaded")])[0]
        fuel.update(minor=(gallons * price + 5000) // 10000, under=[(f"{gallons // 1000}.{gallons % 1000:03d} gal @ {price // 1000}.{price % 1000:03d}/gal", None)])
        items = [fuel, *self.goods(rng.sample(NAMES["fuel"], rng.randint(1, 2)))]
        for item in items:
            item["mark"] = rng.choice(("T", "N")) if self.c["mark"] != "none" else None
        return items

    def off_row(self, item_before):
        label, description = self.rng.choice(OFF_LABELS)
        minor = self.rng.randint(25, max(item_before["minor"] // 2, 26))
        return blank(label=label, description=description, minor=-minor, off=True, plain=True)

    # -- A receipt --

    def receipt(self):
        rng, c = self.rng, self.c
        kind = self.kind
        merchant = rng.choice(MERCHANTS[kind])
        self.at(merchant)
        if kind == "online":
            self.at(f"Order #{rng.randint(4400000, 4499999)}")
        if kind == "fuel":
            self.at(f"Pump {rng.randint(1, 12)}")
        if self.jpy:
            self.at("Currency JPY")
        items = {"pos": self.pos_items, "online": self.online_items, "dining": self.dining_items, "fuel": self.fuel_items}[kind]()
        if c["off"] != "none" and kind in ("pos", "online"):
            items.insert(1, self.off_row(items[0]))
        style = "was" if c["was"] else c["columns"]
        self.heading(style)
        split, rows, broken = (2 if c["pages"] == 2 else None), 0, False
        for item in items:
            if split is not None and not broken and rows >= split and not item.get("plain"):
                self.break_page()
                broken = True
            self.print_row(item)
            rows += 0 if item.get("plain") else 1  # A page of a table with quantity and unit price columns needs two full rows to have columns (FR-04).
        goods = sum(item["minor"] for item in items)
        out = self.summary(items, goods)
        return {"kind": kind, "receipt_kind": KIND_OF[kind], "merchant": merchant, "jpy": self.jpy, "items": out["items"], "pages": len(self.pages), "page_items": self.pages,
                **{name: value for name, value in out.items() if name != "items"}}

    def summary(self, items, goods):
        rng, c = self.rng, self.c
        self.y -= 8
        tax_lines, tenders, notes, charge_items = [], [], [], []
        labels = {}
        printed = {"subtotal": None, "discount": None, "tax": None, "tip": None, "gratuity": None}
        if c["subtotal"]:
            self.cells(rng.choice(SUBTOTAL_LABELS), (TOTAL, self.money(goods)))
            printed["subtotal"] = goods
        total = goods
        if c["charge"]:
            label = rng.choice(CHARGES[self.kind])
            minor = rng.randint(50, 600) if not self.jpy else 100
            self.cells(label, (TOTAL, self.money(minor)))
            total += minor
            charge_items.append(blank(label=label, description=label, minor=minor, charge=True, row=False, cite=label))
        if c["discount"]:
            minor = rng.randint(100, max(goods // 5, 101))
            self.cells(rng.choice(("Discounts", "Order Discount", "Promotion")), (TOTAL, f"-{self.money(minor)}"))
            total -= minor
            printed["discount"] = minor
        tax = 0
        if c["tax"] == "coded":
            sums = {}
            for item in items:
                if item["mark"] in TAX_CODES and not item["off"]:
                    sums[item["mark"]] = sums.get(item["mark"], 0) + item["minor"]
            for code, taxable in sums.items():
                minor = percent_of(taxable, TAX_CODES[code])
                rate = f"{TAX_CODES[code] // 100}.{TAX_CODES[code] % 100:02d}000"
                self.cells(f"{code} = GA TAX {rate} on ${plain(taxable)}", (TOTAL, plain(minor)))
                tax_lines.append((code, minor))
                tax += minor
            printed["tax"] = tax if tax_lines else None
        elif c["tax"] == "one":
            tax = percent_of(goods, 1000 if self.jpy else 650)
            self.cells(rng.choice(TAX_LABELS), (TOTAL, self.money(tax)))
            printed["tax"] = tax
        total += tax
        for name, label in (("tip", "Tip"), ("gratuity", rng.choice(("Gratuity", "Service Charge")))):
            if c["tip"] == ("tip" if name == "tip" else "gratuity"):
                minor = percent_of(goods, 1800)
                self.cells(label, (TOTAL, self.money(minor)))
                printed[name] = minor
                labels[name] = label
                total += minor
        labels["total"] = rng.choice(TOTAL_LABELS)
        self.cells(labels["total"], (TOTAL, self.money(total)))
        if c["tenders"] == "card":
            label = "Paid with Visa ending 4821" if self.kind == "online" else "VISA ****4821"
            self.cells(label, (TOTAL, self.money(total)))
            tenders.append({"type": "card", "minor": total, "four": "4821", "label": label})
        elif c["tenders"] == "cash":
            given = total + rng.choice((0, 37, 150, 420, 1000)) if not self.jpy else total + rng.choice((0, 3, 50, 200))
            self.cells("CASH", (TOTAL, self.money(given)))
            self.cells("CHANGE DUE", (TOTAL, self.money(given - total)))
            tenders.append({"type": "cash", "minor": given, "four": None, "label": "CASH"})
        if c["savings"]:
            self.cells("TOTAL SAVINGS", (TOTAL, "3.00"))
        worked = [item for item in items if item["worked"]]
        for item in items:
            if item["off"]:
                notes.append(f"\"{item['description']}\" is printed as money off, so it was recorded as money off.")
            if item["worked"]:
                notes.append(f"worked out as {item['quantity']} × {item['unit_printed']} = {self.money(item['minor'])}")
        return {"items": [*items, *charge_items], "subtotal": printed["subtotal"], "goods": goods, "discount": printed["discount"], "tax": printed["tax"],
                "tax_lines": tax_lines, "tip": printed["tip"], "gratuity": printed["gratuity"], "total": total, "labels": labels, "tenders": tenders, "notes": notes,
                "guesses": ["line_total_worked_out"] * len(worked), "charge": charge_items[0]["minor"] if charge_items else None}

    # -- An invoice --

    def invoice(self):
        rng, c = self.rng, self.c
        number = 2041 + 7 * self.number + rng.randint(0, 3) * 100
        issued = date(2026, 10, 1) + timedelta(days=7 * self.number)
        due = issued + timedelta(days=30)
        merchant = rng.choice(MERCHANTS["invoice"])
        us = lambda day: f"{day.month:02d}/{day.day:02d}/{day.year}"  # noqa: E731
        for text in (merchant, f"Invoice Number INV-{number}", f"Invoice Date {us(issued)}", f"Due Date {us(due)}", "Bill To: Example Household"):
            self.at(text)
        self.y -= 8
        self.heading("invoice")
        rows = []
        for label, description in rng.sample(NAMES["invoice"], rng.randint(2, 3)):
            tenths, rate = rng.choice((20, 25, 40, 120) if not rows else (10, 20, 25, 40, 120)), rng.choice((1250, 4000, 8500, 2500, 3999)) * 100
            if c["rate"] and not rows:
                tenths, rate = 1200, 850  # 120 × 0.085 = 10.20
            rows.append(blank(label=label, description=description, minor=product(tenths, rate), quantity=quantity_text(tenths), unit_minor=(rate + 50) // 100,
                              unit_text=rate_text(rate) if rate % 100 else None, unit_printed=rate_text(rate), cite=label))
        for item in rows:
            self.cells(item["label"], (QTY, item["quantity"]), (UNIT, item["unit_printed"]), (TOTAL, plain(item["minor"])))
        goods = sum(item["minor"] for item in rows)
        self.y -= 8
        self.cells(rng.choice(SUBTOTAL_LABELS), (TOTAL, plain(goods)))
        lines = list(rows)
        total = goods
        discount = shipping = tax = None
        if c["discount"]:
            discount = rng.randint(200, max(goods // 5, 201))
            label = rng.choice(("Discount", "Discounts"))
            self.cells(label, (TOTAL, f"-{plain(discount)}"))
            lines.append(blank(label=label, description=label, minor=-discount, kind="credit", row=False, cite=label))
            total -= discount
        if c["charge"]:
            label = rng.choice(CHARGES["invoice"])
            shipping = rng.randint(300, 1500)
            self.cells(label, (TOTAL, plain(shipping)))
            lines.append(blank(label=label, description=label, minor=shipping, row=False, cite=label))
            total += shipping
        if c["tax"] == "one":
            tax = percent_of(goods - (discount or 0), 825)
            self.cells("Sales Tax 8.25%", (TOTAL, plain(tax)))
            lines.append(blank(label="Sales Tax", description="Sales Tax", minor=tax, kind="tax_fee", row=False, cite="Sales Tax"))
            total += tax
        paid = {"paid": total, "unpaid": 0, "partial": total // 2 // 100 * 100}[c["payment"]]
        self.cells(rng.choice(TOTAL_LABELS[:2]), (TOTAL, plain(total)))
        self.cells("Amount Paid", (TOTAL, plain(paid)))
        self.cells("Balance Due", (TOTAL, plain(total - paid)))
        return {"kind": "invoice", "receipt_kind": None, "merchant": merchant, "jpy": False, "number": f"INV-{number}", "issued": issued.isoformat(), "due": due.isoformat(),
                "issued_text": us(issued), "due_text": us(due), "items": lines, "goods": goods, "subtotal": goods, "discount": discount, "shipping": shipping, "tax": tax,
                "total": total, "paid": paid, "balance": total - paid, "pages": 1, "page_items": self.pages, "notes": [], "guesses": [], "tenders": [], "tax_lines": []}

    def document(self):
        return self.invoice() if self.kind == "invoice" else self.receipt()


# --- Coverage ------------------------------------------------------------------------------------------------------------------------

def variations(layout):
    """The FR-174 variations a layout holds, by tag (the generator test requires each at least once over the cases)."""
    c = layout.choices
    seen = {f"kind:{kind}" for kind in c["kinds"]}
    seen.add(f"receipts:{len(layout.documents)}" if c["kind"] != "invoice" else f"invoices:{len(layout.documents)}")
    seen.add(f"heading:{c['heading']}")
    if len(layout.pages) == 2 and len(layout.documents) == 1:
        seen.add("pages:2")
    if c["currency"] == "JPY":
        seen.add("currency:whole")
    for doc in layout.documents:
        items = doc["items"]
        if doc["kind"] == "invoice":
            seen.add(f"payment:{c['payment']}")
            seen.update(tag for tag, held in (("invoice:discount", doc["discount"]), ("invoice:charge", doc["shipping"]), ("invoice:tax", doc["tax"]), ("invoice:no_tax", doc["tax"] is None),
                                              ("invoice:rate3", any(item.get("unit_text") for item in items))) if held)
            continue
        seen.add(f"subtotal:{'printed' if doc['subtotal'] is not None else 'not'}")
        seen.update(tag for tag, held in (
            ("code:before", any(item["code"] for item in items)), ("mark:apart", c["mark"] == "apart" and any(item["mark"] for item in items)),
            ("mark:joined", c["mark"] == "joined" and any(item["mark"] for item in items)), ("count", any(text.endswith(" ea") for item in items for text, _ in item.get("under", []))),
            ("weight", any(item["weight"] for item in items)), ("volume", doc["kind"] == "fuel"), ("reference", any(text == "Regular Price" for item in items for text, _ in item.get("under", []))),
            ("side:plain", any(text in PLAIN_SIDES for item in items for text, _ in item.get("under", []))), ("side:priced", any(item.get("plain") and not item["off"] for item in items)),
            ("off", any(item["off"] for item in items)), ("tax:none", doc["tax"] is None), ("tax:one", doc["tax"] is not None and not doc["tax_lines"]), ("tax:coded", bool(doc["tax_lines"])),
            ("tip", doc["tip"] is not None), ("gratuity", doc["gratuity"] is not None), ("charge", doc["charge"] is not None), ("discount", doc["discount"] is not None),
            ("tender:card", any(t["type"] == "card" for t in doc["tenders"])), ("tender:cash", any(t["type"] == "cash" for t in doc["tenders"])), ("savings", c["savings"]),
            ("worked", any(item["worked"] for item in items)), ("rate3", any(item.get("unit_text") for item in items)), ("was", c["was"] and doc["kind"] == "online"),
            (f"columns:{c['columns']}", doc["kind"] == "online")) if held)
        if any(item["off"] for item in items):
            seen.add(f"off:{c['off']}")
        if doc["kind"] == "online":
            seen.add(f"columns:{c['columns']}")
    return sorted(seen)
