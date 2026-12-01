"""Synthetic PDF fixtures, stubs and expected values for the pdf-table-engine-receipts contract (specs/pdf-table-engine-receipts/test-contract.md "Fixtures").

Builders return `make_pdf` pages (positioned-item dicts, 10 pt Helvetica, page 612 x 792). Expected values are the contract's tables written out by hand
below, never computed from the code under test. Every page ends with a words-only footer at (40, 40), so the reader never sends it to the vision model and no
amount is in it: receipts `This receipt is for your records. Amounts are in US dollars.`, invoices `This invoice is for your records. Amounts are in US dollars.`
(RC-JPY: `... Amounts are in Japanese yen.`). A right-aligned amount's left x is its right edge minus its Helvetica width (`table_engine_fixtures.width`); the
bill fixtures' `left`, `amounts_at` and `heading` are reused.

Three kinds of names:
- `FIXTURES` maps a contract fixture name (RC-GROC, GROC-JOINED, RC-ONLINE, ONLINE-ODD, INV-TEXT, INV-MULTI ...) to a builder of its pages.
- `*_ENGINE` values are the engine-level facts the contract states (SL-01), as printed text: per fixture its item rows (label, product code, mark, the printed text
  in each column left to right, "" where none is printed), joined lines, anchors, unplaced lines and tables. `EXP_*` values are the Record expectations (minor
  units), written here so later slices share them.
- `STUB_*` values are the reasoning model's answers as plain data (the contract's "Doubles" table); nothing here needs a store.
- The `*_pcheck` and `label_and_amount_lines` helpers are the contract's P-checks and FR-155's accounting, recounted from the saved words.
"""

import re

from bill_engine_fixtures import amounts_at, heading, left, mini_items
from table_engine_fixtures import put, row_items, width

FOOTER = "This receipt is for your records. Amounts are in US dollars."
INVOICE_FOOTER = "This invoice is for your records. Amounts are in US dollars."
YEN_FOOTER = "This receipt is for your records. Amounts are in Japanese yen."
R = 520  # The right edge of the amount column.


def page_of(items, footer=FOOTER):
    """A page: the items and the footer at (40, 40)."""
    return {"items": [*items, (40, 40, footer)]}


def mark(y, text, x=R + 8):
    """A tax-code mark printed apart, at x (its left)."""
    return [(x, y, text)]


def joined(y, amount, tag, right=R):
    """An amount and its mark as one word (`12.99T`), the amount's digits ending at `right`."""
    return [(round(right - width(amount), 3), y, amount + tag)]


def trailing(y, amount, right=R):
    """`0.50-`: the digits end at `right`, the minus past it."""
    return [(round(right - width(amount), 3), y, amount + "-")]


def under(y, label, amount=None, x=60):
    """A line under a row, at x; with an amount printed in the amount column."""
    return row_items(y, [(x, label), *([(R, amount, True)] if amount else [])])


# --- RC-GROC: the grocery POS slip (one page, no heading) ----------------------------------------------------------------------------------

GROC_TAX = [("T = GA TAX 7.75000 on $12.99", "1.01"), ("B = GA TAX 7.75000 on $46.19", "1.73")]


def groc_items(items=None, count="10 @ 4.19 ea", subtotal="59.18", total="61.92", weight=False, stray=False, mark_form="apart", tax=None, tender=None):
    """RC-GROC's items. `mark_form` is "apart" or "joined" (GROC-JOINED); `weight` makes GROC-WEIGHT (the Little Veg row and its count line replaced by
    `4011 BANANAS` and its weight line); `count` is the count line under row 2 (GROC-COUNT-BAD prints `10 @ 4.29 ea`); `stray` adds GROC-STRAY's line."""
    rows = items or [("071057174 RUFFLES", "4.29", "BF"), ("211180042 LITLE VEGET", "41.90", "BF"), ("07200120 WATER FILTER", "12.99", "T")]
    if weight:
        rows = [rows[0], ("4011 BANANAS", "1.36", "BF"), rows[2]]
    found = left(780, "SYNTH MART")
    ys = [744, 728, 700]
    for y, (label, amount, tag) in zip(ys, rows):
        found += row_items(y, [(40, label)]) + (joined(y, amount, tag) if mark_form == "joined" else row_items(y, [(R, amount, True)]) + mark(y, tag))
    found += left(716, "2.31 lb @ 0.59/lb" if weight else count, 60)
    found += under(688, "Regular Price", "15.99")
    found += amounts_at(664, "SUBTOTAL", (R, subtotal))
    taxes = tax or ([GROC_TAX[0], ("B = GA TAX 7.75000 on $5.65", "0.24")] if weight else GROC_TAX)
    for y, (label, amount) in zip((648, 632), taxes):
        found += amounts_at(y, label, (R, amount))
    found += amounts_at(616, "TOTAL", (R, total))
    found += amounts_at(600, "VISA ****4821", (R, tender or total))
    found += amounts_at(584, "CHANGE DUE", (R, "0.00"))
    found += amounts_at(560, "TOTAL SAVINGS", (R, "3.00"))
    if stray:
        found += row_items(676, [(40, "Bottle return slip"), (590, "0.10", True)])
    return found


def groc_weight_items():
    return groc_items(weight=True, subtotal="18.64", total="19.89")


# --- RC-ONLINE: the online order (one page, headed) ------------------------------------------------------------------------------------------

ONLINE_ROWS = [("USB-C Cable 2m", "2", "7.99", "15.98"), ("Wireless Mouse", "1", "24.99", "24.99"), ("Desk Lamp", "1", "39.99", "39.99")]
ONLINE_HEADS = {"std": ("Item", "Qty", "Price", "Total"), "odd": ("Product", "Count", "Each", "Sum")}


def online_items(heads="std", columns=((330, 0), (420, 1), (R, 2)), was=None, rows=None, subtotal="80.96", total="84.05", tender=None, discount="-8.00", shipping="5.99",
                 swap=False):
    """RC-ONLINE's items. `columns` are (right edge, index into a row's (qty, price, total)): ONLINE-SWAP prints the price at 330 and the quantity at 420;
    `heads` is "std", "odd", None (no heading) or the words of a ready heading; `was` is ONLINE-WAS's (right edge, texts) extra column with its edge."""
    rows = rows or ONLINE_ROWS
    found = left(780, "SYNTH SHOP ONLINE") + left(768, "Order #4401304")
    edges = [edge for edge, _ in columns]
    if was:
        edges = [290, 360, 430, R]
        columns = ((290, 0), (360, "was"), (430, 1), (R, 2))
    words = ONLINE_HEADS.get(heads, heads)
    if words:
        if was:
            words = ("Item", "Qty", "Was", "Price", "Total")
            found += row_items(740, [(40, words[0])] + [(edge, text, True) for edge, text in zip(edges, words[1:])])
        else:
            found += row_items(740, [(40, words[0])] + [(edge, text, True) for edge, text in zip(edges, words[1:])])
    for number, row in enumerate(rows):
        y = 724 - 16 * number
        cells = [(40, row[0])]
        for edge, source in columns:
            text = was[number] if source == "was" else row[1:][source]
            cells.append((edge, text, True))
        found += row_items(y, cells)
    found += amounts_at(668, "Subtotal", (R, subtotal))
    if shipping:
        found += amounts_at(652, "Shipping", (R, shipping))
    found += amounts_at(636, "Discounts", (R, discount))
    found += amounts_at(620, "Tax", (R, "5.10"))
    found += amounts_at(604, "Order Total", (R, total))
    found += amounts_at(580, "Paid with Visa ending 4821", (R, tender or total))
    return found


def online_swap_items():
    return online_items(heads=None, columns=((330, 1), (420, 0), (R, 2)))


def online_was_items(equal=False):
    values = ("15.98", "24.99", "39.99") if equal else ("9.99", "29.99", "49.99")
    return online_items(heads=None if equal else "std", was=values)


def online_qty_items(bad=False):
    """ONLINE-QTY: `Qty` at 420 and `Price` at 520, no Total column; ONLINE-QTY-BAD prints `Subtotal 81.96`, `Order Total 85.05` and tender 85.05."""
    rows = [(label, qty, price, total) for label, qty, price, total in ONLINE_ROWS]
    found = online_items(heads=("Item", "Qty", "Price"), columns=((420, 0), (R, 1)), rows=rows, subtotal="81.96" if bad else "80.96",
                         total="85.05" if bad else "84.05")
    return found


# --- RC-DINE, RC-COUPON, RC-SMALL, RC-JPY -----------------------------------------------------------------------------------------------------

def dine_items():
    found = left(780, "SYNTH BURGER BAR")
    found += amounts_at(744, "Burger", (R, "14.50")) + left(732, "No onions", 60)
    found += amounts_at(716, "Fries", (R, "4.25")) + row_items(704, [(60, "+ Cheese"), (R, "1.00", True)])
    for y, label, amount in ((680, "Subtotal", "19.75"), (664, "Delivery Fee", "2.00"), (648, "Tax", "1.63"), (632, "Tip", "4.00"), (616, "Total", "27.38")):
        found += amounts_at(y, label, (R, amount))
    return found


def coupon_items(form="trailing"):
    """RC-COUPON and its sign variants: trailing minus `0.50-`, `(0.50)`, `-0.50`, `0.50 CR` and `COUPON` with an unsigned `0.50`."""
    found = left(780, "SYNTH GROCER") + amounts_at(744, "MILK", (R, "3.49"))
    found += left(732, "COUPON", 60)
    found += {"trailing": trailing(732, "0.50"), "paren": row_items(732, [(R, "(0.50)", True)]), "lead": row_items(732, [(R, "-0.50", True)]),
              "cr": row_items(732, [(R, "0.50 CR", True)]), "word": row_items(732, [(R, "0.50", True)])}[form]
    found += amounts_at(716, "BREAD", (R, "2.50")) + amounts_at(692, "SUBTOTAL", (R, "5.49")) + amounts_at(676, "TAX", (R, "0.00")) + amounts_at(660, "TOTAL", (R, "5.49"))
    return found


def small_items(values=("4.50", "3.25", "7.75", "0.64", "8.39"), top=780, name="SYNTH CAFE", rows=("COFFEE", "MUFFIN")):
    """RC-SMALL (the USD whole-number variant of SC-169 passes `4`, `3`, `7`, `1`, `8`)."""
    first, second, subtotal, tax, total = values
    found = left(top, name) + amounts_at(top - 36, rows[0], (R, first)) + amounts_at(top - 52, rows[1], (R, second))
    found += amounts_at(top - 76, "SUBTOTAL", (R, subtotal)) + amounts_at(top - 92, "TAX", (R, tax)) + amounts_at(top - 108, "TOTAL", (R, total))
    return found


def small_rate_items():
    """RC-SMALL-RATE (SC-155 step 3): `COFFEE` 4.50 and `MUFFIN` 2 at 3.459 = 6.92 (2 × 3.459 = 6.918); `SUBTOTAL 11.42`, `TAX 0.64`, `TOTAL 12.06`. The contract prints no
    heading (CR1-3 restored this: SL-04 had added one): MUFFIN's printed 2 (r 330) and 3.459 (r 420) are lone cells, so the item engine takes them as the quantity and the
    unit price only because 2 x 3.459, rounded half up to the cent, is the row's 6.92."""
    found = left(780, "SYNTH CAFE") + amounts_at(744, "COFFEE", (R, "4.50"))
    found += row_items(728, [(40, "MUFFIN"), (330, "2", True), (420, "3.459", True), (R, "6.92", True)])
    return found + amounts_at(704, "SUBTOTAL", (R, "11.42")) + amounts_at(688, "TAX", (R, "0.64")) + amounts_at(672, "TOTAL", (R, "12.06"))


def charge_items(subtotal="10.00", discount=None, total="15.00"):
    """The plan's hand-worked receipts for the shares of a summary charge (P7.8): `WIDGET` 6.00 and `GADGET` 4.00 (a lone row is no table, so the 10.00 of goods is two),
    `Shipping` 5.00 printed after the subtotal, no tax (0.00), and an order discount of 3.00 printed after Shipping, or not."""
    found = left(780, "SYNTH SHOP") + amounts_at(744, "WIDGET", (R, "6.00")) + amounts_at(728, "GADGET", (R, "4.00"))
    found += amounts_at(712, "Subtotal", (R, subtotal)) + amounts_at(696, "Shipping", (R, "5.00"))
    if discount:
        found += amounts_at(680, "Discounts", (R, discount))
    return found + amounts_at(664, "Tax", (R, "0.00")) + amounts_at(648, "Total", (R, total))


def jpy_items():
    found = left(780, "SYNTH KONBINI") + left(768, "Currency JPY")
    found += amounts_at(744, "4901234567890 ONIGIRI", (R, "150")) + amounts_at(728, "4901234567891 GREEN TEA", (R, "120"))
    return found + amounts_at(704, "SUBTOTAL", (R, "270")) + amounts_at(688, "TAX", (R, "27")) + amounts_at(672, "TOTAL", (R, "297"))


def small_2p_pages():
    first = left(780, "SYNTH CAFE") + amounts_at(744, "COFFEE", (R, "4.50")) + amounts_at(728, "MUFFIN", (R, "3.25"))
    second = left(780, "Also on this order: one bottled water at 1.00.") + amounts_at(756, "SUBTOTAL", (R, "8.75")) + amounts_at(740, "TAX", (R, "0.64"))
    second += amounts_at(724, "TOTAL", (R, "9.39"))
    return [page_of(first), page_of(second)]


def stack_pages():
    """Two RC-SMALL-shaped receipts one above the other on one page (CR1-4, FR-167): SYNTH CAFE's `COFFEE` 4.50, `MUFFIN` 3.25, total 8.39; below it SYNTH BAKERY's `BAGEL`
    3.00, `TEA` 2.00, `SUBTOTAL 5.00`, `TAX 0.40`, `TOTAL 5.40`."""
    return [page_of(small_items() + small_items(("3.00", "2.00", "5.00", "0.40", "5.40"), top=560, name="SYNTH BAKERY", rows=("BAGEL", "TEA")))]


def cross_pages():
    """Two receipts on two pages (CR2-2, FR-154, FR-167): page 1 is `COFFEE` 4.50, `MUFFIN` 3.25 and `Subtotal 7.75` with no total; page 2 is another receipt, `Shipping`
    5.00 and `Notebook` 10.00 above `Total 15.00` with no subtotal, where `Shipping` comes before an item and so is an item itself."""
    first = left(780, "SYNTH CAFE") + amounts_at(744, "COFFEE", (R, "4.50")) + amounts_at(728, "MUFFIN", (R, "3.25")) + amounts_at(704, "Subtotal", (R, "7.75"))
    second = left(780, "SYNTH STATIONERY") + amounts_at(744, "Shipping", (R, "5.00")) + amounts_at(728, "Notebook", (R, "10.00")) + amounts_at(704, "Total", (R, "15.00"))
    return [page_of(first), page_of(second)]


def stack_prose_pages():
    """RC-SMALL with, below it on the same page, a region of its own that has no item row: a line of prose and its own subtotal, tax and total (CR1-4 c)."""
    second = left(560, "Also on this order: one bottled water at 1.00.") + amounts_at(540, "SUBTOTAL", (R, "8.75")) + amounts_at(524, "TAX", (R, "0.64"))
    return [page_of(small_items() + second + amounts_at(508, "TOTAL", (R, "9.39")))]


# --- INV-TEXT, INV-RATE, INV-DISC, INV-SUBBAD, INV-MULTI ------------------------------------------------------------------------------------

QTY, UNIT = 330, 420
INV_TEXT_ROWS = [("Widget A", "4", "12.50", "50.00"), ("Install labor", "2.5", "40.00", "100.00")]


def invoice_items(number="INV-2041", date="10/01/2026", due="10/31/2026", rows=INV_TEXT_ROWS, subtotal="150.00", shipping="10.00", tax="12.38", total="172.38",
                  paid="172.38", balance="0.00", discount=None, shift=0, sums=True):
    """One invoice page's items, INV-TEXT's layout: the key lines, the headed table, the summary and the payment lines. `shift` moves every line below the
    rows down (INV-RATE: 16 pt for its extra row); a `discount` line is printed between Subtotal and Shipping (INV-DISC), the lines below it 8 pt lower."""
    found = left(780, "ACME SUPPLY CO") + left(768, f"Invoice Number {number}") + left(756, f"Invoice Date {date}") + left(744, f"Due Date {due}")
    found += left(732, "Bill To: Example Household")
    found += row_items(708, [(40, "Description"), (QTY, "Qty", True), (UNIT, "Unit Price", True), (R, "Amount", True)])
    for index, (label, qty, price, amount) in enumerate(rows):
        found += row_items(692 - 16 * index, [(40, label), (QTY, qty, True), (UNIT, price, True), (R, amount, True)])
    if not sums:
        return found
    y = 652 - shift
    found += amounts_at(y, "Subtotal", (R, subtotal))
    if discount:
        y -= 8
        found += amounts_at(y, "Discount", (R, discount))
    if shipping:
        y -= 16
        found += amounts_at(y, "Shipping", (R, shipping))
    y -= 16
    found += amounts_at(y, f"Sales Tax {'8.25%'}", (R, tax))
    for label, amount in (("Total", total), ("Amount Paid", paid), ("Balance Due", balance)):
        y -= 16
        found += amounts_at(y, label, (R, amount))
    return found


def invoice_rate_items():
    return invoice_items(rows=[*INV_TEXT_ROWS, ("Printing", "120", "0.085", "10.20")], subtotal="160.20", tax="13.22", total="183.42", paid="183.42", shift=16)


def invoice_disc_items():
    return invoice_items(discount="-15.00", total="157.38", paid="157.38")


INV_PAGES = [
    dict(),
    dict(number="INV-2042", date="10/08/2026", due="11/07/2026", rows=[("Widget A", "2", "12.50", "25.00")], subtotal="25.00", shipping="5.00", tax="2.06",
         total="32.06", paid="0.00", balance="32.06"),
    dict(number="INV-2043", date="10/15/2026", due="11/14/2026", rows=[("Install labor", "1", "40.00", "40.00")], subtotal="40.00", shipping=None, tax="3.30",
         total="43.30", paid="43.30", balance="0.00"),
]


def invoice_pages(*numbers, without_totals=()):
    """INV-MULTI's pages (1 to 3); `without_totals` leaves page k's `Total`, `Amount Paid` and `Balance Due` lines out (INV-JOIN)."""
    pages = []
    for number in numbers:
        items = invoice_items(**INV_PAGES[number - 1])
        pages.append(page_of(_without(items) if number in without_totals else items, INVOICE_FOOTER))
    return pages


def _without(items):
    """The items of an invoice page without the three lines `Total`, `Amount Paid` and `Balance Due` and their amounts (the lowest three printed lines)."""
    ys = sorted({y for _, y, _ in items})[:3]
    return [item for item in items if item[1] not in ys]


# --- The fixtures by name --------------------------------------------------------------------------------------------------------------------------

def pair_pages():
    return [page_of(groc_items()), page_of(small_items())]


FIXTURES = {
    "RC-GROC": lambda: [page_of(groc_items())],
    "GROC-JOINED": lambda: [page_of(groc_items(mark_form="joined"))],
    "GROC-SUB": lambda: [page_of(groc_items(subtotal="59.28"))],
    "GROC-WEIGHT": lambda: [page_of(groc_weight_items())],
    "GROC-COUNT-BAD": lambda: [page_of(groc_items(count="10 @ 4.29 ea"))],
    "GROC-STRAY": lambda: [page_of(groc_items(stray=True))],
    "RC-ONLINE": lambda: [page_of(online_items())],
    "ONLINE-ODD": lambda: [page_of(online_items(heads="odd"))],
    "ONLINE-SWAP": lambda: [page_of(online_swap_items())],
    "ONLINE-WAS": lambda: [page_of(online_was_items())],
    "ONLINE-WAS-EQ": lambda: [page_of(online_was_items(equal=True))],
    "ONLINE-QTY": lambda: [page_of(online_qty_items())],
    "ONLINE-QTY-BAD": lambda: [page_of(online_qty_items(bad=True))],
    "ONLINE-BADTOTAL": lambda: [page_of(online_items(total="85.05"))],
    "RC-DINE": lambda: [page_of(dine_items())],
    "RC-COUPON": lambda: [page_of(coupon_items())],
    "COUPON-PAREN": lambda: [page_of(coupon_items("paren"))],
    "COUPON-LEAD": lambda: [page_of(coupon_items("lead"))],
    "COUPON-CR": lambda: [page_of(coupon_items("cr"))],
    "COUPON-WORD": lambda: [page_of(coupon_items("word"))],
    "RC-SMALL": lambda: [page_of(small_items())],
    "SMALL-WHOLE": lambda: [page_of(small_items(("4", "3", "7", "1", "8")))],
    "RC-PAIR": pair_pages,
    "RC-JPY": lambda: [page_of(jpy_items(), YEN_FOOTER)],
    "RC-SMALL-2P": small_2p_pages,
    "INV-TEXT": lambda: invoice_pages(1),
    "INV-RATE": lambda: [page_of(invoice_rate_items(), INVOICE_FOOTER)],
    "INV-DISC": lambda: [page_of(invoice_disc_items(), INVOICE_FOOTER)],
    "INV-SUBBAD": lambda: [page_of(invoice_items(subtotal="160.00"), INVOICE_FOOTER)],
    "INV-MULTI": lambda: invoice_pages(1, 2, 3),
    "INV-JOIN": lambda: invoice_pages(1, 2, 3, without_totals=(2,)),
    "INV-MIXED": lambda: [*invoice_pages(1, 2), page_of(mini_items(1), INVOICE_FOOTER)],
}
NOT_NATIVE = frozenset()

# The record tests' own fixtures (SL-04), kept apart so the engine-level P-checks over `FIXTURES` stay as they were.
RECORD_FIXTURES = {
    "SMALL-RETURN": lambda: [page_of(small_items(("4.50", "3.25", "1.25", "0.00", "1.25"), rows=("COFFEE", "RETURN MUFFIN")))],
    "RC-SMALL-RATE": lambda: [page_of(small_rate_items())],
    "RC-STACK": stack_pages,
    "RC-STACK-PROSE": stack_prose_pages,
    "RC-CROSS": cross_pages,
    "RC-SMALL-3P": lambda: [page_of(small_items(name=f"SYNTH CAFE {number}")) for number in (1, 2, 3)],
    "CHARGE-PLAIN": lambda: [page_of(charge_items())],
    "CHARGE-DISCOUNT": lambda: [page_of(charge_items(total="12.00", discount="-3.00"))],
    "CHARGE-INSIDE": lambda: [page_of(charge_items(subtotal="7.00", total="12.00", discount="-3.00"))],
}


# --- The engine-level facts (SL-01): as printed -----------------------------------------------------------------------------------------------

def row(label, code, tag, *cells, joined_kinds=()):
    return {"label": label, "code": code, "mark": tag, "cells": list(cells), "joined": list(joined_kinds)}


GROC_ROWS = [row("RUFFLES", "071057174", "BF", "4.29"), row("LITLE VEGET", "211180042", "BF", "41.90", joined_kinds=("count",)),
             row("WATER FILTER", "07200120", "T", "12.99", joined_kinds=("reference",))]
GROC_ANCHORS = [("subtotal", "59.18"), ("tax", "1.01"), ("tax", "1.73"), ("total", "61.92"), ("tender", "61.92"), ("tender", "0.00"), ("information", "3.00")]
GROC_TAX_CODES = [("T", "1.01"), ("B", "1.73")]
GROC_WEIGHT_ROWS = [GROC_ROWS[0], row("BANANAS", "4011", "BF", "1.36", joined_kinds=("weight",)), GROC_ROWS[2]]
GROC_WEIGHT_ANCHORS = [("subtotal", "18.64"), ("tax", "1.01"), ("tax", "0.24"), ("total", "19.89"), ("tender", "19.89"), ("tender", "0.00"), ("information", "3.00")]
ONLINE_FACTS = [row("USB-C Cable 2m", None, None, "2", "7.99", "15.98"), row("Wireless Mouse", None, None, "1", "24.99", "24.99"),
                row("Desk Lamp", None, None, "1", "39.99", "39.99")]
ONLINE_ANCHORS = [("subtotal", "80.96"), ("summary_charge", "5.99"), ("order_discount", "-8.00"), ("tax", "5.10"), ("total", "84.05"), ("tender", "84.05")]
DINE_ROWS = [row("Burger", None, None, "14.50", joined_kinds=("side",)), row("Fries", None, None, "4.25"), row("+ Cheese", None, None, "1.00")]
DINE_ANCHORS = [("subtotal", "19.75"), ("summary_charge", "2.00"), ("tax", "1.63"), ("tip", "4.00"), ("total", "27.38")]
COUPON_ROWS = [row("MILK", None, None, "3.49"), row("COUPON", None, None, "0.50-"), row("BREAD", None, None, "2.50")]
COUPON_PRINTED = {"RC-COUPON": "0.50-", "COUPON-PAREN": "(0.50)", "COUPON-LEAD": "-0.50", "COUPON-CR": "0.50 CR", "COUPON-WORD": "0.50"}
COUPON_ANCHORS = [("subtotal", "5.49"), ("tax", "0.00"), ("total", "5.49")]
SMALL_ROWS = [row("COFFEE", None, None, "4.50"), row("MUFFIN", None, None, "3.25")]
SMALL_ANCHORS = [("subtotal", "7.75"), ("tax", "0.64"), ("total", "8.39")]
JPY_ROWS = [row("ONIGIRI", "4901234567890", None, "150"), row("GREEN TEA", "4901234567891", None, "120")]
JPY_ANCHORS = [("subtotal", "270"), ("tax", "27"), ("total", "297")]
INV_ROWS = [row("Widget A", None, None, "4", "12.50", "50.00"), row("Install labor", None, None, "2.5", "40.00", "100.00")]
INV_ANCHORS = [("subtotal", "150.00"), ("summary_charge", "10.00"), ("tax", "12.38"), ("total", "172.38"), ("tender", "172.38"), ("balance_due", "0.00")]
INV_RATE_ROWS = [*INV_ROWS, row("Printing", None, None, "120", "0.085", "10.20")]
INV_RATE_ANCHORS = [("subtotal", "160.20"), ("summary_charge", "10.00"), ("tax", "13.22"), ("total", "183.42"), ("tender", "183.42"), ("balance_due", "0.00")]
INV_DISC_ANCHORS = [("subtotal", "150.00"), ("order_discount", "-15.00"), ("summary_charge", "10.00"), ("tax", "12.38"), ("total", "157.38"), ("tender", "157.38"),
                    ("balance_due", "0.00")]
INV_MULTI = [([row("Widget A", None, None, "4", "12.50", "50.00"), row("Install labor", None, None, "2.5", "40.00", "100.00")], INV_ANCHORS),
             ([row("Widget A", None, None, "2", "12.50", "25.00")],
              [("subtotal", "25.00"), ("summary_charge", "5.00"), ("tax", "2.06"), ("total", "32.06"), ("tender", "0.00"), ("balance_due", "32.06")]),
             ([row("Install labor", None, None, "1", "40.00", "40.00")],
              [("subtotal", "40.00"), ("tax", "3.30"), ("total", "43.30"), ("tender", "43.30"), ("balance_due", "0.00")])]

# --- Record expectations (minor units), shared with later slices ---------------------------------------------------------------------------------

EXP_GROC = {"items": [("Ruffles", 429), ("Little Veg", 4190), ("Water Filter", 1299)], "codes": ["071057174", "211180042", "07200120"], "tax_codes": ["BF", "BF", "T"],
            "subtotal": 5918, "tax": 274, "total": 6192, "tip": None, "tax_lines": [("T", 101), ("B", 173)], "shares": [445, 4347, 1400]}
EXP_ONLINE = {"items": [("USB-C Cable 2m", 1598), ("Wireless Mouse", 2499), ("Desk Lamp", 3999), ("Shipping", 599)], "subtotal": 8096, "discount": 800, "tax": 510,
              "tip": None, "total": 8405}
EXP_DINE = {"items": [("Burger", 1450), ("Fries", 425), ("+ Cheese", 100), ("Delivery Fee", 200)], "subtotal": 1975, "tax": 163, "tip": 400, "total": 2738}
EXP_SMALL = {"items": [("Coffee", 450), ("Muffin", 325)], "subtotal": 775, "tax": 64, "total": 839}
EXP_INV_TEXT = {"items": [("Widget A", 5000), ("Install labor", 10000), ("Shipping", 1000), ("Sales Tax", 1238)], "total": 17238, "subtotal": 15000, "tax": 1238,
                "paid": 17238, "balance": 0}

# --- STUBS: the model's answers as plain data (classes right) -----------------------------------------------------------------------------------

STUB_GROC = {"kind": "grocery", "items": [("Ruffles", "071057174", "BF"), ("Little Veg", "211180042", "BF"), ("Water Filter", "07200120", "T")],
             "category": "groceries", "tax_lines": [("T", "1.01"), ("B", "1.73")], "tender": ("VISA", "61.92", "4821")}
STUB_GROC_WRONG = {**STUB_GROC, "items": [("Ruffles", None, None), ("Little Veg", None, None), ("Water Filter", None, None)], "amounts": ["5.29", "42.90", "13.99"],
                   "little_veg": ("9", "4.66"), "subtotal": "60.18", "tax_lines": [("T", "2.01"), ("B", "2.73")], "tax": "4.74", "total": "64.92", "tender": ("VISA", "64.92", "4821")}
STUB_ONLINE = {"kind": "general", "items": ["USB-C Cable 2m", "Wireless Mouse", "Desk Lamp"], "category": "electronics", "lamp_category": "home",
               "subtotal": "80.96", "discount": "8.00", "tax": "5.10", "total": "84.05", "tender": ("Visa", "84.05", "4821")}
STUB_ONLINE_WRONG = {"amounts": ["16.98", "25.99", "40.99"], "quantities": ["3", "2", "2"], "unit_prices": ["8.99", "25.99", "40.99"], "subtotal": "81.96",
                     "tax": "6.10", "discount": "9.00", "total": "85.05"}
STUB_DINE = {"kind": "dining", "items": ["Burger", "Fries", "+ Cheese", "No onions"], "category": "dining", "tip": "4.00", "total": "27.38", "subtotal": "20.75", "tax": "2.63"}
STUB_INV = {"invoice_number": "INV-2041", "lines": ["Widget A", "Install labor", "Shipping", "Sales Tax"], "category": "household"}
STUB_INV_WRONG = {"invoice_total": "173.38", "subtotal": "151.00", "tax": "13.38", "paid": "173.38", "quantities": ["5", "3"], "unit_prices": ["13.50", "41.00"]}


# --- P-checks and accounting (recounted from the saved words) ----------------------------------------------------------------------------------

COUNTISH = re.compile(r"\s*\d+(?:\.\d+)?\s*(?:@|x|×)\s*\$?\s*\d[\d,]*\.\d+\s*(?:ea\.?|each|/\s*ea\.?)?\s*|"
                      r"\s*\d+(?:\.\d+)?\s*(?:lb|lbs|kg|g|oz|gal)\s*@\s*\$?\d[\d,]*\.\d+\s*/\s*\w+\s*", re.IGNORECASE)
AMOUNT_WORD = re.compile(r"[-+(]?\$?\d[\d,]*\.\d+\)?-?(?:CR|[A-Z]{1,3})?|[-+(]?\$?\d[\d,]*\)?-?")


def label_and_amount_lines(rows_of_words, size):
    """The page's label-and-amount lines, recounted from the saved words (FR-155): each visual row whose first run starts with a letter or digit-led label (one or
    more words, not an amount) and that prints an amount or whole number in a later run (more than 1.5 font sizes after the label's end), or that is a
    count, weight or volume line. A number inside the label's own run is label text, never counted. `rows_of_words` are lists of (text, left, right)."""
    found = []
    for index, words in enumerate(rows_of_words):
        text = " ".join(word[0] for word in words)
        if COUNTISH.fullmatch(text):
            found.append(index)
            continue
        runs, current = [], []
        for word in words:
            if current and word[1] - current[-1][2] > size * 1.5:
                runs.append(current)
                current = []
            current.append(word)
        if current:
            runs.append(current)
        first = runs[0] if runs else []
        if first and any(re.search(r"[A-Za-z]", word[0]) for word in first) and any(
                AMOUNT_WORD.fullmatch(word[0]) for run in runs[1:] for word in run):
            found.append(index)
    return found


__all__ = ["FIXTURES", "put", "heading"]
