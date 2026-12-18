"""A receipt's money divided by item category (docs/money.md, "Item categories and splits").

One receipt can hold several kinds of spending: a hot dog, a mattress and groceries on one Costco
receipt. Each item carries its own category, and the amount actually paid is shared out so the
categories add up exactly to it:

1. An item's own amount is its line total less any discount printed on it.
2. An order-wide discount (the printed subtotal differing from the items, or a printed Discounts line taken off the subtotal,
   discount_off) is shared by item amount.
3. Tax is shared by amount across the items the receipt marks as taxed, or across every item
   when none are marked. A receipt that printed a tax line per tax code shares each line's amount across the
   items carrying that code (tax_parts).
4. A tip is dining.
5. A difference between the receipt and what was charged (a tip added after signing) is dining for a
   dining receipt, otherwise shared by amount.
6. An item whose Paid you set (receipt_items.paid_minor) takes that amount; the rest of what was paid is shared by the
   other items in proportion to their shares (pin).

Shares are exact fractions until the end; largest-remainder rounding keeps the sum exact.
"""

from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction
import math
from typing import NamedTuple

from ..core.money import format_minor
from ..core.trace import NULL

DINING = "dining"


def share(amount, weights):
    """Exact shares of amount in proportion to weights, or None when the weights give no proportion."""
    total = sum(weights)
    if total == 0:
        return None
    return [Fraction(amount) * weight / total for weight in weights]


def rounded(values, target):
    """Whole units summing exactly to target (the exact sum of values): floor each, then give the rest to the largest remainders."""
    floors = [math.floor(value) for value in values]
    order = sorted(range(len(values)), key=lambda index: (floors[index] - values[index], index))
    for index in order[:target - sum(floors)]:
        floors[index] += 1
    return floors


def item_amount(item):
    """The line less its discount; a returned (negative) line's discount makes the refund smaller."""
    total = item.get("line_total_minor") or 0
    discount = abs(item.get("discount_minor") or 0)
    return total + discount if total < 0 else total - discount


def discount_off(subtotal, discount, tax, tip, total, charges=0):
    """How much of a receipt's printed order-wide discount comes off its printed subtotal: all of it ("Subtotal 89.99,
    Discounts 8.99, Total 84.04"), or none when the subtotal already has it taken off (subtotal, any summary charges, tax and
    tip make the total without it). None stands for nothing printed. charges: the receipt's summary charges (Shipping), printed
    outside its subtotal."""
    if not discount:
        return 0
    if subtotal is not None and total is not None and subtotal + (charges or 0) + (tax or 0) + (tip or 0) == total:
        return 0
    return discount


def tax_basis(items):
    """What each item weighs when the receipt's tax is shared: its amount where the receipt marks it taxed, or every item's
    amount when no taxed item has one (the rule allocate() spreads tax by, and the rule behind an item's "with tax" note)."""
    base = [item_amount(item) for item in items]
    taxed = [value if item.get("taxed") else 0 for item, value in zip(items, base)]
    return taxed if sum(taxed) else base


class TaxPlan(NamedTuple):
    """How a receipt's tax is shared. parts: [(amount, weights, tax code or None)], each amount spread over its weights.
    by_code: each part is one printed tax line's. issues: what to tell the reader. codes: {item index: the tax line code the item belongs to}."""
    parts: list
    by_code: bool
    issues: list
    codes: dict
    lines: dict[int, list[str]] | None = None

    def included(self, index):
        """Whether item index holds part of the tax: some part with an amount gives it weight, within weights that add up to something."""
        return any(amount and sum(weights) != 0 and weights[index] != 0 for amount, weights, _ in self.parts)


def printed_code(text):
    """A tax code as compared: no spaces, upper case ("" when none)."""
    return "".join((text or "").split()).upper()


def tax_parts(items, tax, tax_lines, source, currency=None):
    """The TaxPlan for a receipt's tax (docs/money.md "Item categories and splits"). items: dicts as allocate() takes, with
    tax_code. tax_lines: line dictionaries or (code, amount magnitude or None) pairs in printed order. source: the receipt's tax_source.
    Without per-code tax lines it is today's rule (tax_basis), except that a receipt read with neither tax lines nor a legend
    spreads tax over every item when any item's taxed answer is empty."""
    if source == "tax_lines" and tax_lines:
        lines = [line if isinstance(line, dict) else {"code": line[0], "amount": line[1]} for line in tax_lines]
        if all(line.get("covers") is not None for line in lines):
            return by_coverage(items, tax or 0, lines, currency)
        plan = by_tax_line(items, tax or 0, lines, currency)
        if plan is not None:
            return plan
    if not tax:
        return TaxPlan([], False, [], {})
    if source == "printed" and any(item.get("taxed") is None for item in items):
        return TaxPlan([(tax, [item_amount(item) for item in items], None)], False, [], {})
    return TaxPlan([(tax, tax_basis(items), None)], False, [], {})


def by_tax_line(items, tax, tax_lines, currency):
    """tax_parts() for a receipt with per-code tax lines: one part per code when the lines add up to the tax and every code has
    items to carry it, else tax_basis over the items' stored taxed flags and the reason. None when no line has a code. A tax of
    zero has nothing to share, so it gets no parts, but lines that don't add up to it are still named."""
    amounts = {}  # code -> summed amount, or None when a line of that code couldn't be read.
    for line in tax_lines:
        code, amount = (line["code"], line["amount"]) if isinstance(line, dict) else line
        code = printed_code(code)
        if code:
            before = amounts.get(code, 0)
            amounts[code] = None if before is None or amount is None else before + amount
    if not amounts:
        return None
    members, codes, issues = {code: [] for code in amounts}, {}, []
    for index, item in enumerate(items):
        code = printed_code(item.get("tax_code"))
        name = item.get("description") or f"Item {index + 1}"
        found = sorted(line for line in amounts if line in code) if code else []
        if len(found) == 1:
            members[found[0]].append(index)
            codes[index] = found[0]
        elif found:
            issues.append(f"{name} carries more than one tax line's code ({', '.join(found)}), so it got no share of either.")
        elif code:
            issues.append(f"{name}'s tax code {code} matches no tax line, so it got no tax line's share.")
    return line_plan(items, tax, currency, amounts, members, codes, issues, {code: code for code in amounts})


def by_coverage(items, tax, lines, currency=None):
    """Keep even identically labelled lines separate, using the saved whole marks."""
    members = {line["ref"]: [] for line in lines}
    amounts = {line["ref"]: line["amount"] for line in lines}
    labels, counts = {}, {}
    for line in lines:
        code = line["code"]
        n = counts[code] = counts.get(code, 0) + 1
        suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        labels[line["ref"]] = code if n == 1 else f"{code} ({n}{suffix})"
    codes, refs, issues = {}, {}, []
    for index, item in enumerate(items):
        mark = printed_code(item.get("tax_code"))
        if not mark:
            continue
        found = [line for line in lines if mark in line["covers"]["marks"]]
        if found:
            codes[index] = " and ".join(line["code"] for line in found)
            refs[index] = [line["ref"] for line in found]
            for ref in refs[index]:
                members[ref].append(index)
        elif mark not in lines[0]["covers"]["none"]:
            name = item.get("description") or f"Item {index + 1}"
            issues.append(f"{name}'s tax code {mark} isn't in the tax lines' coverage, so it got no tax line's share.")
    return line_plan(items, tax, currency, amounts, members, codes, issues, labels, refs)


def suggest_coverage(items, lines):
    """Keep two witnesses per reachable sum. More cannot change uniqueness."""
    totals = {}
    for item in items:
        mark = printed_code(item.get("tax_code"))
        if mark:
            totals[mark] = totals.get(mark, 0) + item_amount(item)
    rates = []
    for line in lines:
        try:
            rate = Decimal((line.get("rate_text") or "").strip().removesuffix("%").strip())
        except InvalidOperation:
            rate = None
        if rate is None or not rate.is_finite() or not 0 <= rate <= 100 or line.get("amount") is None:
            return {"message": "Each tax line needs a rate and an amount to suggest coverage."}
        rates.append(rate)
    sums = {0: [()]}
    for mark, amount in totals.items():
        # Snapshot the witnesses too, so a zero or negative amount cannot reuse this mark.
        for total, groups in [(total, tuple(groups)) for total, groups in sums.items()]:
            choices = sums.setdefault(total + amount, [])
            choices.extend(group + (mark,) for group in groups[:2 - len(choices)])
    coverage, multiple = {}, False
    for line, rate in zip(lines, rates):
        fits = []
        for total, groups in sums.items():
            if line.get("taxable") is not None and abs(total) != line["taxable"]:
                continue
            exact = abs(total) * rate / 100
            if any(exact.to_integral_value(rounding=mode) == line["amount"] for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN)):
                fits.extend(groups)
                if len(fits) > 1:
                    break
        if not fits:
            return {"message": "No assignment fits; choose by hand."}
        multiple |= len(fits) > 1
        coverage[line["ref"]] = list(fits[0])
    if multiple:
        return {"message": "More than one assignment fits; choose by hand."}
    used = set().union(*coverage.values())
    return {"coverage": coverage, "none": [mark for mark in totals if mark not in used]}


def line_plan(items, tax, currency, amounts, members, codes, issues, labels, refs=None):
    """Both membership rules share the same trust checks and fallback."""
    weights = {code: [item_amount(item) if index in members[code] else 0 for index, item in enumerate(items)] for code in amounts}
    text = lambda amount: format_minor(amount, currency) if currency else f"{Decimal(amount).scaleb(-2):,.2f}"
    reasons = [f"The {labels[code]} tax line's amount couldn't be read, so tax was shared across the taxed items." for code, amount in amounts.items() if amount is None]
    if not reasons and sum(amounts.values()) != abs(tax):
        reasons.append(f"The tax lines ({text(sum(amounts.values()))}) don't add up to the tax ({text(abs(tax))}), so tax was shared across the taxed items.")
    reasons += [f"The {labels[code]} tax line has no items carrying its code, so tax was shared across the taxed items." for code in amounts if not members[code]]
    reasons += [f"The {labels[code]} tax line's items add up to nothing, so tax was shared across the taxed items."
                for code, amount in amounts.items() if amount and members[code] and sum(weights[code]) == 0]
    if reasons or not tax:
        return TaxPlan([(tax, tax_basis(items), None)] if tax else [], False, [*issues, *reasons], {})
    sign = -1 if tax < 0 else 1
    return TaxPlan([(sign * amount, weights[code], labels[code]) for code, amount in amounts.items()], True, issues, codes, refs)


def record(recorder, values, target, labels, currency):
    """A live recorder (core/trace.py) gets each share rounded down, and the cents largest-remainder rounding handed out
    as the rounding row, so the steps add up to target."""
    if not recorder.live:
        return
    floors = [math.floor(value) for value in values]
    for label, floor in zip(labels, floors):
        recorder.add(label, floor, currency)
    recorder.round(target - sum(floors), currency, method="largest_remainder",
                   note="Each share is exact until the end, then rounded down; the cents left go one each to the largest remainders.")


def allocate(items, subtotal, tax, tip, target, fallback, recorder=NULL, currency=None, tax_parts=None, one_category=False, tip_category=None):
    """[(item index or None, category, minor units)] summing to target.
    items: dicts with line_total_minor, discount_minor, taxed and category (None falls back to fallback), and a
    description for a live recorder's step labels. tax_parts: a TaxPlan's parts, each spread over its own weights; None
    spreads tax over tax_basis(items). one_category: the receipt counts wholly under fallback, its category (a dining receipt
    once FR-10 has applied, docs/money.md "Item categories and splits"): every item takes it whatever the item says, the tip
    row takes it too (dining when the receipt has none), and a positive difference is one row no item carries, never spread.
    tip_category, when given, replaces the tip row's category alone (the footer finds that row by it, FR-27)."""
    receipt_category = fallback
    fallback = fallback or "uncategorized"
    amounts = [Fraction(item_amount(item)) for item in items]
    extra = []  # (category, amount) that no item carries.

    def spread(amount, weights, category=None):
        if not amount:
            return
        parts = share(amount, weights)
        if parts is None:
            extra.append((category or fallback, Fraction(amount)))
            return
        for index, part in enumerate(parts):
            amounts[index] += part

    base = [item_amount(item) for item in items]
    if subtotal is not None:
        spread(subtotal - sum(base), base)
    if tax_parts is not None:
        for amount, weights, _ in tax_parts:
            spread(amount, weights)
    elif tax:
        spread(tax, tax_basis(items))
    if tip:
        extra.append((tip_category or (receipt_category or DINING if one_category else DINING), Fraction(tip)))
    difference = target - sum(amounts) - sum(amount for _, amount in extra)
    if difference > 0 and (one_category or fallback == DINING):
        extra.append((fallback if one_category else DINING, difference))
    else:
        spread(difference, [max(amount, 0) for amount in amounts] if any(amount > 0 for amount in amounts) else amounts)
    values = [*amounts, *(amount for _, amount in extra)]
    whole = rounded(values, target)
    rows = [(index, fallback if one_category else item.get("category") or fallback, whole[index]) for index, item in enumerate(items)]
    rows += [(None, category, whole[len(items) + index]) for index, (category, _) in enumerate(extra)]
    if recorder.live:
        record(recorder, values, target, [label(items, index, category) for index, category, _ in rows], currency)
    return rows


class Pinned(NamedTuple):
    """pin()'s answer. rows: allocate()'s rows with your Paid amounts in place, summing to target. unplaced: what no item without a
    Paid of yours could take, carried as one amount no item carries (0 when every cent found an item). flipped: the description of
    an item whose share the rest turned the other way round (a sale's item to a refund), or None."""
    rows: list
    unplaced: Fraction
    flipped: object


def pin(rows, pinned, target, items, fallback=None, recorder=NULL, currency=None):
    """allocate()'s rows with each item in pinned (item index -> signed minor units, an item's Paid as you set it) taking that amount
    exactly, and the difference that leaves against target shared by the other items in proportion to their shares, so the rows
    still add up to target (docs/money.md "Item categories and splits"). An amount no item carries (a tip) keeps its share. When no
    other item can take the difference it is one amount no item carries, under fallback, and unplaced says how much. A live
    recorder gets this pass: each row as it ends, then the rounding."""
    values = [Fraction(pinned[index]) if index in pinned else Fraction(amount) for index, _, amount in rows]
    free = [position for position, (index, _, _) in enumerate(rows) if index is not None and index not in pinned]
    difference = target - sum(values)
    weights = [values[position] for position in free]
    if any(weight > 0 for weight in weights):
        weights = [max(weight, 0) for weight in weights]
    parts = share(difference, weights) if difference and free else None
    unplaced, extra = Fraction(0), []
    if parts is not None:
        for position, part in zip(free, parts):
            values[position] += part
    elif difference:
        unplaced = Fraction(difference)
        extra = [(None, fallback or "uncategorized")]
        values.append(unplaced)
    shaped = [*((index, category) for index, category, _ in rows), *extra]
    flipped = next((items[index].get("description") or f"Item {index + 1}" for position, (index, _, amount) in enumerate(rows)
                    if position in free and amount and values[position] and (values[position] > 0) != (amount > 0)), None)
    whole = rounded(values, target)
    if recorder.live:
        record(recorder, values, target, [label(items, index, category) + (" (Paid you set)" if index in pinned else "") for index, category in shaped], currency)
    return Pinned([(index, category, amount) for (index, category), amount in zip(shaped, whole)], unplaced, flipped)


def label(items, index, category):
    """A share's step label: the item and its category, or the category of an amount no item carries (a tip)."""
    if index is None:
        return f"{category.capitalize()}: an amount no item carries"
    return f"{items[index].get('description') or 'Item ' + str(index + 1)} · {category}"


def scale(rows, target, recorder=NULL, items=(), currency=None):
    """allocate()'s rows resized to sum exactly to target, each keeping its proportion (a person's part of a shared receipt)."""
    total = sum(amount for _, _, amount in rows)
    if not total:
        return [(index, category, int(amount)) for index, category, amount in rows]
    values = [Fraction(amount) * target / total for _, _, amount in rows]
    whole = rounded(values, target)
    if recorder.live:
        record(recorder, values, target, [label(items, index, category) for index, category, _ in rows], currency)
    return [(index, category, amount) for (index, category, _), amount in zip(rows, whole)]


def line_shares(items, total):
    """{member id: minor units} for a bill shared by line (docs/family.md "Sharing a bill by line"), adding up exactly to
    total: each person's own lines, plus a part of everything no line names anyone on (taxes, fees, other lines, amounts
    no line carries) in proportion to their own lines. Empty when no line names anyone, or their lines add up to nothing."""
    tagged: dict = {}
    for item in items:
        if item.get("member_id"):
            tagged[item["member_id"]] = tagged.get(item["member_id"], 0) + item_amount(item)
    base = sum(tagged.values())
    if not tagged or base <= 0 or any(amount < 0 for amount in tagged.values()):
        return {}
    people = list(tagged)
    values = [Fraction(tagged[person]) + Fraction(total - base) * tagged[person] / base for person in people]
    return dict(zip(people, rounded(values, total)))


def by_line(rows, items, member_id):
    """allocate()'s rows cut down to one person's part of a bill shared by line: their own lines' shares, and each share
    no one is named on in proportion to their own lines. Exact fractions; scale() rounds them to the person's part."""
    owner = lambda index: None if index is None else items[index].get("member_id")
    tagged: dict = {}
    for index, _, amount in rows:
        if owner(index):
            tagged[owner(index)] = tagged.get(owner(index), 0) + amount
    base, mine = sum(tagged.values()), tagged.get(member_id, 0)
    found = []
    for index, category, amount in rows:
        if owner(index) == member_id:
            found.append((index, category, Fraction(amount)))
        elif owner(index) is None and base:
            found.append((index, category, Fraction(amount) * mine / base))
    return found or [(None, "uncategorized", Fraction(0))]


def equal_shares(total, count):
    """total divided into count whole parts that add up exactly: the first parts get the extra units (50.00 / 3 = 16.67, 16.67, 16.66)."""
    if count < 1:
        raise ValueError("Choose at least one person to share it.")
    base, extra = divmod(abs(total), count)
    sign = -1 if total < 0 else 1
    return [sign * (base + (1 if index < extra else 0)) for index in range(count)]


def by_category(rows):
    """{category: minor units} from allocate()'s rows."""
    totals = {}
    for _, category, amount in rows:
        totals[category] = totals.get(category, 0) + amount
    return totals
