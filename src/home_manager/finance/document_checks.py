"""The arithmetic checks document forms add (specs/document-forms FR-07 – FR-09, FR-21, FR-26, FR-28; specs/bill-kinds
FR-49): each a function of
printed values, run with the NULL recorder when a document is read (documents/extraction.py normalize) and with a live
one for its trace (finance/document_traces.py), so the page's figure and its trace are the same calculation.

Each returns (computed_minor, compared_minor, passes). Products of printed decimals (hours × rate, volume × price,
count × unit price) round half-up to the minor unit and pass within one minor unit; sums must be exact.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ..core.money import EXPONENTS, NUMBER, format_minor
from ..core.trace import NULL
from .splits import discount_off

TOLERANCE = 1  # Minor units a rounded product may differ from its printed amount.


def decimal(text):
    """A printed decimal ("80.00", "3.459", "1,500.00") as an exact Decimal, or None when it isn't one number."""
    numbers = NUMBER.findall(text or "")
    if len(numbers) != 1:
        return None
    try:
        return Decimal(numbers[0].replace(",", ""))
    except InvalidOperation:
        return None


def product(first_text, second_text, compared_minor, currency, label, recorder=NULL):
    """first × second (printed decimals, the second a price per unit in currency), rounded half-up to the minor unit,
    against the printed amount. None when either isn't a printed number."""
    first, second = decimal(first_text), decimal(second_text)
    if first is None or second is None or currency not in EXPONENTS:
        return None
    exact = first * second
    computed = int((exact * (Decimal(10) ** EXPONENTS[currency])).quantize(Decimal(1), ROUND_HALF_UP))
    recorder.step(label, "+" if computed >= 0 else "−", abs(computed), currency)
    recorder.round(0, currency, method="half_up_minor", note=f"{first_text} × {second_text} = {exact}")
    return computed, compared_minor, compared_minor is not None and abs(computed - compared_minor) <= TOLERANCE


def fuel(volume_text, price_text, amount_minor, currency, recorder=NULL):
    """A fuel receipt's volume × price per unit against its fuel amount (FR-07)."""
    return product(volume_text, price_text, amount_minor, currency, f"{volume_text} × {price_text}", recorder)


def unit_line(count_text, unit_price_text, line_minor, currency, recorder=NULL):
    """A line sold as several units: its printed count × unit price against its line total (FR-09)."""
    return product(count_text, unit_price_text, line_minor, currency, f"{count_text} × {unit_price_text}", recorder)


def dining(subtotal, tax, tip, gratuity, total, currency, recorder=NULL, charges=0):
    """A dining receipt's subtotal + summary charges (a delivery fee, printed outside the subtotal) + tax + tip + included gratuity against its total
    (FR-08, FR-161): an included gratuity is part of the sum, never on top of it, and an unprinted tip adds nothing (it isn't 0). None unless subtotal,
    tax and total are printed."""
    if None in (subtotal, tax, total):
        return None
    recorder.add("Subtotal", subtotal, currency)
    if charges:
        recorder.add("Summary charges", charges, currency)
    recorder.add("Tax", tax, currency)
    for label, amount in (("Gratuity", gratuity), ("Tip", tip)):
        if amount is None:
            recorder.step(f"{label} (not printed)", "+", 0, currency, missing=True)
        else:
            recorder.add(label, amount, currency)
    computed = subtotal + charges + tax + (tip or 0) + (gratuity or 0)
    return computed, total, computed == total


def amount_paid(printed, gifts, other_tenders, currency, recorder=NULL):
    """What a receipt paid partly by gift card counts (FR-09, D15): its printed total less its gift-card deductions.
    Compared with the other printed tenders' sum when there is one; with none, it passes exactly when the deductions
    don't exceed the printed total. None without a printed total or a gift card."""
    if printed is None or not gifts:
        return None
    recorder.step("Total", "+", abs(printed), currency)
    for number, gift in enumerate(gifts, 1):
        recorder.step("Gift card" + (f" {number}" if len(gifts) > 1 else ""), "−", abs(gift), currency)
    computed = abs(printed) - sum(abs(gift) for gift in gifts)
    passes = computed == other_tenders if other_tenders is not None else computed >= 0
    return computed, other_tenders, passes


def hours_rate(hours_text, rate_text, amount_minor, currency, recorder=NULL):
    """A pay line's hours × rate against its this-period amount (FR-21)."""
    return product(hours_text, rate_text, amount_minor, currency, f"{hours_text} hours × {rate_text}", recorder)


def deposit_splits(amounts_minor, net_minor, currency, recorder=NULL):
    """The direct-deposit splits' sum against net pay (FR-21). None unless every split has an amount."""
    if not amounts_minor or any(amount is None for amount in amounts_minor):
        return None
    for number, amount in enumerate(amounts_minor, 1):
        recorder.add(f"Deposit {number}", amount, currency)
    computed = sum(amounts_minor)
    return computed, net_minor, net_minor is not None and computed == net_minor


def bank_summary(opening, deposits, withdrawals, closing, currency, recorder=NULL):
    """A bank statement's printed summary against itself (FR-26): opening + deposits − withdrawals = closing. Totals
    count by magnitude, whatever sign was printed. None unless all four are printed."""
    if None in (opening, deposits, withdrawals, closing):
        return None
    recorder.add("Opening balance", opening, currency)
    recorder.step("Deposits", "+", abs(deposits), currency)
    recorder.step("Withdrawals", "−", abs(withdrawals), currency)
    computed = opening + abs(deposits) - abs(withdrawals)
    return computed, closing, computed == closing


def discount_parts(amounts):
    """(the order-wide discount taken off the subtotal, the part already inside it) for a receipt's amounts (splits.discount_off). The amounts may carry
    `charges`: the summary charges (Shipping) printed outside the subtotal."""
    discount = amounts.get("discount_minor") or 0
    off = discount_off(amounts["subtotal_minor"], discount, amounts["tax_minor"], amounts["tip_minor"], amounts["total_minor"], amounts.get("charges"))
    return off, discount - off


def summary_charges(items):
    """What a receipt's items that mark a summary charge (Shipping, a delivery fee) add up to: 0 when it has none, which leaves every other receipt checked as it was.
    items: dicts with `line_total_minor` and `details` (a dict, or None), a rejected item already left out."""
    return sum(item["line_total_minor"] or 0 for item in items if "summary_charge" in (item.get("details") or {}))


def goods(items):
    """A receipt's items without its summary charges (Shipping, a delivery fee): the lines its subtotal is made of. Each item is a dict whose `details` (a dict, or
    None) may mark it `summary_charge`."""
    return [item for item in items if "summary_charge" not in (item.get("details") or {})]


ITEM_SUM = "Item line totals ("
SUBTOTAL_DERIVED = "worked out from the total"


def item_sum_check(items, amounts, currency, derived=False):
    """A receipt's item-sum check: its lines add up to its subtotal (less a discount the subtotal already has taken off). (checked, issue):
    checked is False when the lines can't be checked (no subtotal, no lines, a line with no amount or a discount of its own) and issue
    is the warning text when they don't add up, else None. An item whose details mark a summary charge isn't a line of the subtotal and is skipped.
    derived: the subtotal was worked out from the total, so no discount comes off the lines and the warning says so. Run when a document is read (documents/extraction.py normalize) and again when its lines
    change (finance/ledger.py refresh_item_sum), so a stored warning is always this calculation's."""
    items = goods(items)  # A summary charge is printed outside the subtotal (FR-162).
    lines = [item["line_total_minor"] for item in items]
    subtotal = amounts["subtotal_minor"]
    if not lines or None in lines or subtotal is None or any(item["discount_minor"] for item in items):
        return False, None
    counted = sum(lines) - (0 if derived else discount_parts(amounts)[1])
    if counted == subtotal:
        return True, None
    if derived:
        return True, (f"Item line totals ({format_minor(counted, currency)}) do not equal the subtotal {SUBTOTAL_DERIVED} "
                      f"less tax{' and tip' if amounts['tip_minor'] else ''} ({format_minor(subtotal, currency)}).")
    return True, f"Item line totals ({format_minor(counted, currency)}) do not equal the subtotal ({format_minor(subtotal, currency)})."


def bill_lines(lines, compared_minor, currency, recorder=NULL):
    """A bill's charge lines added up (specs/bill-kinds FR-49), against its printed new charges, or its amount due when
    no new charges are printed. lines: (label, signed minor) pairs, a credit negative. None without lines, or when a
    line has no amount."""
    if not lines or any(minor is None for _, minor in lines):
        return None
    for label, minor in lines:
        recorder.add(label, minor, currency)
    computed = sum(minor for _, minor in lines)
    return computed, compared_minor, compared_minor is not None and computed == compared_minor


def bill_carried(previous, payments, new, due, currency, recorder=NULL):
    """A bill's carried amounts against its amount due (FR-49): previous balance − payments + new charges = amount due.
    Payments count by magnitude. A printed 0.00 counts as printed; None unless all four are."""
    if None in (previous, payments, new, due):
        return None
    recorder.add("Previous balance", previous, currency)
    recorder.step("Payments", "−", abs(payments), currency)
    recorder.add("New charges", new, currency)
    computed = previous - abs(payments) + new
    return computed, due, computed == due


CARD_TERMS = (("Payments", "−"), ("Credits", "−"), ("Purchases", "+"), ("Fees", "+"), ("Interest", "+"))


def card_summary(previous, payments, credits, purchases, fees, interest, balance, currency, recorder=NULL):
    """A card statement's printed summary against itself (FR-28): previous − payments − credits + purchases + fees +
    interest = statement balance, by magnitude. A printed 0.00 counts as printed; None unless all are."""
    if None in (previous, payments, credits, purchases, fees, interest, balance):
        return None
    recorder.add("Previous balance", previous, currency)
    computed = previous
    for (label, op), amount in zip(CARD_TERMS, (payments, credits, purchases, fees, interest)):
        recorder.step(label, op, abs(amount), currency)
        computed += abs(amount) if op == "+" else -abs(amount)
    return computed, balance, computed == balance
