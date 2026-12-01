"""What a receipt's or invoice's printed columns mean (specs/pdf-table-engine-receipts FR-156, FR-157, FR-163's proof, OD-9; plan P4).

`read` takes a saved PDF reading, finds its item tables with `documents/item_tables`, decides each table's column roles from the printed numbers alone, moves a
table with no line-total column among the other tables, and hands Record the tables in the shape the pay stub and bill adapters make. It is pure and deterministic
like the engine: no store, model, network, clock or randomness. Money stays exact `Decimal` (the engine's tokens) until Record turns it into minor units.

Roles, in the spec's order (FR-156). (a) Quantity and unit price: a pair of columns whose product is a third column on every row printing all three, by the product
rule `document_checks.product` uses; which of the pair is the quantity is G1 (the whole-number column, else the one printing fewer decimal places, else the one
whose heading reads quantity, else the left one). (b) Sums: the column whose signed amounts (FR-157) add up exactly to a target: the printed subtotal (plus an order
discount the subtotal already took off), else the subtotal worked out from the total. (c) Headings break a tie and are the only guide when nothing else decides.
(d) One amount column is the line total. Two columns that both fit and no heading separates are guessed: the right-most is the line total and a `Guess` says so.
Every other column is `other` and never money. When no column fits, a pair of columns whose rounded products add up to a target makes every row's line total that
product (FR-163, OD-8): the rows are `Worked`, each noted and guessed (G2).

Whole numbers (OD-9): an integer column is money for the sum and single-column rules when the currency's exponent is 0 or its values make a target. The currency is
not known to the pure reader, so `read(evidence, currency)` and `for_lines(items, line_ids, currency)` take it (None counts as two decimals).

`for_lines` keeps what lies in one part of a file and decides the roles again on that part's rows and anchors (targets are per part, so a file of two receipts judges
each on its own, and a table cut by a split gives each part its own rows, FR-167). What Record says beyond the cells (summary values, notes for unclassified rows) is
built where Record reads a part, from the kinds named here.
"""

from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations
import re
from types import SimpleNamespace

from ..core.money import EXPONENTS
from ..documents import item_tables
from ..documents.item_tables import MONEY_OFF_WORDS
from ..documents.layout_context import native_page
from .paystub_tables import PageMap, adapt_header, cell_of, evidence_index, multiplies, page_number, spans_of
from .splits import discount_off

ITEM_COLUMN = "item_column"
UNCLASSIFIED_ROW = "unclassified_row"
LINE_TOTAL_WORKED_OUT = "line_total_worked_out"
GUESS_KINDS = (ITEM_COLUMN, UNCLASSIFIED_ROW, LINE_TOTAL_WORKED_OUT)  # FR-175: each adds to `guesses` by kind in the eval.
ROLES = ("line_total", "quantity", "unit_price", "other")

# FR-156 (c): headings only break ties and guide where the numbers decide nothing. Whole words, case-insensitive.
LINE_TOTAL_HEADS = re.compile(r"\b(?:total|amount|ext|extended|line\s+total|sum)\b", re.IGNORECASE)
PRICE_HEAD = re.compile(r"\bprice\b", re.IGNORECASE)  # A line-total heading only when it is the one money heading of the table.
OTHER_HEADS = re.compile(r"\b(?:was|reg|regular|list|orig|original|savings|you\s+save|points|msrp)\b", re.IGNORECASE)
QUANTITY_HEADS = re.compile(r"\b(?:qty|quantity|count|units)\b|#", re.IGNORECASE)  # G1's tie-break; also names a non-money whole-number column `quantity`.
MONEY_OFF_LABEL = re.compile(r"^(?:" + "|".join(sorted((re.escape(word) for word in MONEY_OFF_WORDS), key=len, reverse=True)) + r")\b", re.IGNORECASE)


# --- Contracts (plan P2) -------------------------------------------------------------------------------------------------

@dataclass
class Roles:
    table_id: str
    roles: dict[str, str]  # Column id to line_total, quantity, unit_price or other.
    decided_by: str  # product, sum, heading, single, guess or worked_out.


@dataclass
class Guess:
    kind: str  # item_column, unclassified_row or line_total_worked_out (`GUESS_KINDS`)
    page: int
    table_id: str | None  # The item table the guess concerns, None for a guess about the receipt.
    text: str  # The note shown with the record.


@dataclass
class Worked:
    """A row whose line total is not printed but worked out (FR-163): the printed quantity and unit price as text, and their product rounded half up."""
    quantity_text: str
    unit_price_text: str
    product: Decimal


@dataclass
class ItemTables:
    reading: item_tables.ItemReading  # `tables` holds the item tables only; a table with no line-total column is in `other_tables`.
    roles: list[Roles]  # One per item table, in the same order.
    adapted: list = field(default_factory=list)  # `reading.tables` in Record's table shape (P4), on the pages Record can read; roles by cell index.
    guesses: list[Guess] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # The guesses' texts, in order.
    engine_pages: set[int] = field(default_factory=set)  # Pages holding an adapted item table: Record takes its cells there.
    line_pages: set[int] = field(default_factory=set)  # Pages that have evidence lines.
    lines_of: dict[str, str] = field(default_factory=dict)  # A layout line id to the evidence line id that holds its words.
    worked: dict[str, Worked] = field(default_factory=dict)  # A row id (`<table>-row-<r>`) to its worked-out line total.
    raw: item_tables.ItemReading | None = None  # What the reader found before any role was decided: `for_lines` decides again on a part of it.
    base: dict = field(default_factory=dict)  # Table id to its adapted table before roles (`for_lines` gives each part its own rows and roles).
    currency: str | None = None
    evidence: object = None  # The saved reading `read` was given: `for_lines` reads a part of it again on the part's own lines (FR-167).
    maps: dict = field(default_factory=dict)  # Page number to its `PageMap`, for adapting a part's own tables.
    prepared: list | None = None  # `item_tables.prepare(evidence)`: the pages tokenized and classified once, taken again by every part (FR-167).


# --- Numbers and signs (FR-157) --------------------------------------------------------------------------------------------

def exponent_of(currency):
    return EXPONENTS.get(currency, 2) if currency else 2


def numeric(token):
    return token is not None and (token.kind == "integer" or token.kind == "amount" and token.value[0] is not None)


def magnitude(token):
    return Decimal(token.value) if token.kind == "integer" else token.value[0]


def marker_of(token):
    return token.value[1] if token.kind == "amount" else None


def places_of(token):
    return max(-magnitude(token).as_tuple().exponent, 0)


def money_off_label(row):
    """Whether the row's label (its code already removed) starts with a money-off word (FR-157)."""
    return bool(MONEY_OFF_LABEL.match(row.label.strip()))


def signed(token, off):
    """A line total's amount with its sign (FR-157): a minus, parentheses, a trailing minus and `CR` make it negative; so does an unsigned amount on a row whose
    label starts with a money-off word. An explicit `+` or `DR` is an amount as printed. None for an unreadable amount."""
    found = magnitude(token)
    if found is None:
        return None
    marker = marker_of(token)
    return -found if marker in ("minus", "credit") or marker is None and off else found


def line_total_column(roles):
    return next((column for column, role in roles.roles.items() if role == "line_total"), None)


def money_off(row, roles):
    """Whether a row is money off (FR-157): its line total is printed with a minus, parentheses, a trailing minus or `CR`, or is unsigned on a row whose label
    starts with a money-off word. A returned item keeps today's rule in Record, never this one."""
    token = row.amounts.get(line_total_column(roles))
    return numeric(token) and signed(token, money_off_label(row)) < 0


# --- Targets: what the line totals should add up to (FR-156 b) ----------------------------------------------------------------

def values_of(anchors, kind, plain=None):
    """The printed values of the part's anchors of a kind, in reading order: whole numbers count, a sign never does. `plain` selects tax anchors with (False)
    or without (True) a code."""
    return [magnitude(anchor.token) for anchor in anchors if anchor.kind == kind and numeric(anchor.token) and (plain is None or (anchor.code is None) == plain)]


def targets_of(anchors):
    """What the line totals should add up to, from the part's anchors (plan P4): the printed subtotal, and that plus an order discount the subtotal already took
    off; with no subtotal printed, the subtotal worked out from the total (total less tax, tip, gratuity and summary charges, plus the order discount). Tax is one
    plain tax anchor, else the sum of the coded ones. A balance due and the tenders never count."""
    first = lambda kind: next(iter(values_of(anchors, kind)), None)  # noqa: E731
    plain, coded = values_of(anchors, "tax", plain=True), values_of(anchors, "tax", plain=False)
    tax = plain[0] if plain else sum(coded, Decimal(0))
    discount, tip, gratuity, total = first("order_discount") or Decimal(0), first("tip") or Decimal(0), first("gratuity") or Decimal(0), first("total")
    charges = sum(values_of(anchors, "summary_charge"), Decimal(0))
    found = []
    for subtotal in values_of(anchors, "subtotal"):
        inside = discount - discount_off(subtotal + charges, discount, tax, tip + gratuity, total)
        found += [subtotal, subtotal + inside]
    if not found and total is not None:
        found.append(total - tax - tip - gratuity - charges + discount)
    return list(dict.fromkeys(found))


# --- Roles (FR-156) ------------------------------------------------------------------------------------------------------

def number_text(row, column):
    """The printed number of a cell, None when the row prints none there or it is no number."""
    token = row.amounts.get(column)
    return token.text if numeric(token) else None


def holds(row, first, second, third, currency):
    """first × second = third on a row printing all three, by the product rule (`document_checks.product`); None when the row doesn't print all three."""
    texts = [number_text(row, column) for column in (first, second)]
    token = row.amounts.get(third)
    if None in texts or not numeric(token):
        return None
    code = token.value[2] if token.kind == "amount" and token.value[2] else currency
    result = SimpleNamespace(text=token.text, value=(abs(magnitude(token)), None, code))
    return multiplies(SimpleNamespace(text=texts[0]), SimpleNamespace(text=texts[1]), result)


def whole(table, column):
    return all(places_of(row.amounts[column]) == 0 for row in table.rows if numeric(row.amounts.get(column)))


def heading_of(column):
    return " ".join(column.labels)


def quantity_first(table, first, second):
    """G1: whether the left column of a pair (`first`) is the quantity. The whole-number column; else the one printing fewer decimal places on the rows printing
    both; on a tie the one whose heading reads quantity; else the left one."""
    columns = {column.id: column for column in table.columns}
    if whole(table, first) != whole(table, second):
        return whole(table, first)
    both = [row for row in table.rows if numeric(row.amounts.get(first)) and numeric(row.amounts.get(second))]
    places = [max((places_of(row.amounts[column]) for row in both), default=0) for column in (first, second)]
    if places[0] != places[1]:
        return places[0] < places[1]
    named = [bool(QUANTITY_HEADS.search(heading_of(columns[column]))) for column in (first, second)]
    return named[0] or named[0] == named[1]


def pair_roles(table, first, second):
    """(quantity, unit price) column ids of a pair, G1's order."""
    return (first, second) if quantity_first(table, first, second) else (second, first)


def heading_class(column, only_price):
    """What a column's heading words say (FR-156 c): line_total, other, or None when it says neither or both."""
    text = heading_of(column)
    total = bool(LINE_TOTAL_HEADS.search(text)) or only_price and bool(PRICE_HEAD.search(text))
    other = bool(OTHER_HEADS.search(text))
    return "line_total" if total and not other else "other" if other and not total else None


def adds_up(table, column, targets):
    """Whether a column's signed amounts add up to a target (FR-156 b)."""
    values = [signed(row.amounts[column], money_off_label(row)) for row in table.rows if column in row.amounts]
    return bool(values) and None not in values and sum(values, Decimal(0)) in targets


def guess_for(table, text):
    return Guess(ITEM_COLUMN, table.pages[0], table.id, f"Page {table.pages[0]}: {text}")


def right_most(table, columns):
    order = [column.id for column in table.columns]
    return max(columns, key=order.index)


def tie_break(table, candidates, only_price, summed):
    """The line-total column among columns that all fit (FR-156 c): a heading that says line total (or the only heading that isn't `other`), else the right-most with
    a guess. Returns (column id, decided_by, guesses)."""
    columns = {column.id: column for column in table.columns}
    heads = {column: heading_class(columns[column], only_price) for column in candidates}
    named = [column for column in candidates if heads[column] != "other"]
    total = [column for column in named if heads[column] == "line_total"]
    if len(total) == 1 or not total and len(named) == 1:
        return (total or named)[0], "heading", []
    text = ("two printed columns add up to the subtotal; the right-most was taken as the line total." if summed
            else "the printed columns could not be told apart; the right-most was taken as the line total.")
    return right_most(table, total or named or candidates), "guess", [guess_for(table, text)]


def product_roles(table, targets, currency, money, only_price):
    """(a): ((quantity, unit price, line total) column ids, decided_by, guesses) where quantity × unit price = line total on every row printing all three, and on at least one;
    None when no triple holds. Of several, the ones judged on most rows; several line-total columns among them (a "was" price printed as the total, every quantity
    1) are told apart as (b) and (c) do: the one that adds up, then a heading, then the right-most with a guess."""
    order = {column.id: number for number, column in enumerate(table.columns)}
    found = []
    for third in table.columns:
        if third.id not in money:
            continue
        others = [column.id for column in table.columns if column.id != third.id]
        for first, second in combinations(others, 2):
            judged = [verdict for verdict in (holds(row, first, second, third.id, currency) for row in table.rows) if verdict is not None]
            if judged and all(judged):
                found.append((len(judged), first, second, third.id))
    if not found:
        return None
    best = max(count for count, *_ in found)
    kept = [entry for entry in found if entry[0] == best]
    thirds = sorted({third for _, _, _, third in kept}, key=order.get)
    guesses, by = [], "product"
    if len(thirds) == 1:
        third = thirds[0]
    else:
        summed = [column for column in thirds if adds_up(table, column, targets)]
        pool = summed or thirds
        if len(pool) == 1:
            third = pool[0]
        else:
            third, by, guesses = tie_break(table, pool, only_price, bool(summed))
    first, second = next((first, second) for _, first, second, found_third in kept if found_third == third)
    quantity, unit = pair_roles(table, first, second)
    return (quantity, unit, third), by, guesses


def worked_out(table, targets, exponent):
    """FR-163 (the proof): when no column fits, a pair of columns printing on every row whose products, each rounded half up to the currency's minor unit, add up to
    a target exactly. Returns (quantity column, unit price column, [products], the target) or None."""
    unit = Decimal(1).scaleb(-exponent)
    full = [column.id for column in table.columns if table.rows and all(numeric(row.amounts.get(column.id)) for row in table.rows)]
    for first, second in combinations(full, 2):
        quantity, price = pair_roles(table, first, second)
        products = [(abs(magnitude(row.amounts[quantity])) * abs(magnitude(row.amounts[price]))).quantize(unit, ROUND_HALF_UP) for row in table.rows]
        match = next((target for target in targets if sum(products, Decimal(0)) == target), None)
        if match is not None:
            return quantity, price, products, match
    return None


def decide(table, targets, currency, number=1):
    """The roles of one item table (FR-156 in order), its worked-out rows and its guesses; None when no column of it is a line total and nothing is worked out
    (then it is another table, FR-155). `number` is the printed position of the table's first row among the part's, for the worked-out notes. Returns
    (Roles, {row id: Worked}, [Guess])."""
    exponent = exponent_of(currency)
    columns = [column.id for column in table.columns]
    kinds = {column.id: column.kind for column in table.columns}
    money = [column for column in columns if kinds[column] == "amount" or not exponent]  # OD-9: a whole-number column is money where the currency has no minor unit.
    only_price = sum(1 for column in table.columns if kinds[column.id] == "amount" and column.labels) == 1
    found = product_roles(table, targets, currency, money, only_price)
    roles = {column: "other" for column in columns}
    if found:
        (quantity, unit, total), by, guesses = found
        roles.update({quantity: "quantity", unit: "unit_price", total: "line_total"})
        return Roles(table.id, roles, by), {}, guesses
    holding = [column for column in columns if adds_up(table, column, targets)]  # Integer columns count here when their values make a target (OD-9).
    guesses = []
    if len(holding) == 1:
        total, by = holding[0], "sum"
    elif len(holding) > 1:
        total, by, guesses = tie_break(table, holding, only_price, True)
    else:
        proof = worked_out(table, targets, exponent)
        if proof:
            quantity, unit, products, target = proof
            roles.update({quantity: "quantity", unit: "unit_price"})
            made, notes = {}, []
            for position, (row, product) in enumerate(zip(table.rows, products)):
                texts = (row.amounts[quantity].text, row.amounts[unit].text)
                made[f"{table.id}-row-{row.row}"] = Worked(*texts, product)
                notes.append(Guess(LINE_TOTAL_WORKED_OUT, row.page, table.id,
                                   f"Line {number + position}: no line total is printed; worked out as {texts[0]} × {texts[1]} = {format(product, 'f')}, "
                                   f"which with the other lines makes the subtotal {format(target, 'f')}."))
            return Roles(table.id, roles, "worked_out"), made, notes
        if not money:
            return None
        if len(money) == 1:
            total, by = money[0], "single"
        else:
            heads = {column.id: heading_class(column, only_price) for column in table.columns}
            if all(heads[column] == "other" for column in money):
                return None  # Every heading says the columns are something else and no number says otherwise: another table (FR-155).
            total, by, guesses = tie_break(table, money, only_price, False)
    roles[total] = "line_total"
    for column in table.columns:  # A whole-number column under a quantity heading is the quantity: copied as printed text, never money.
        if column.id != total and column.kind == "integer" and QUANTITY_HEADS.search(heading_of(column)) and "quantity" not in roles.values():
            roles[column.id] = "quantity"
    return Roles(table.id, roles, by), {}, guesses


# --- The adapter (plan P4) -----------------------------------------------------------------------------------------------

def adapt_row(table, entry, columns, mapping):
    """One engine row as Record's row, before its roles are known: cell 0 is the label (the code and mark words left out), then one cell per column in column order,
    blank when the row prints nothing there."""
    identity = f"{table.id}-row-{entry.row}"
    held = {word_id for token in [*entry.amounts.values(), *entry.stray] for word_id in token.word_ids} | set(entry.code_word_ids) | set(entry.mark_word_ids)
    label_words = [word_id for word_id in entry.word_ids if word_id not in held]
    ordered = [*label_words, *[word_id for word_id in entry.word_ids if word_id not in label_words]]
    joined_words = [word_id for item in entry.joined for word_id in item.word_ids]
    line_ids = mapping.lines([*ordered, *joined_words]) or list(entry.line_ids)
    line_id = line_ids[0] if line_ids else ""
    shown = mapping.cites(label_words)
    cells = [cell_of(f"{identity}-cell-0", mapping.line_of.get(label_words[0], line_id) if label_words else line_id, entry.label, label_words, mapping,
                     mapping.lines(label_words), shown if len(shown) > 1 else None, native=True)]
    for number, column in enumerate(columns, 1):
        token = entry.amounts.get(column.id)
        words = token.word_ids if token else []
        cells.append(cell_of(f"{identity}-cell-{number}", mapping.line_of.get(words[0], line_id) if words else line_id, token.text if token else "", words,
                             mapping, mapping.lines(words), native=True))
    joined = [SimpleNamespace(kind=item.kind, line_id=(mapping.lines(item.word_ids) or [item.line_id])[0], word_ids=list(item.word_ids), text=item.text,
                              count=item.count, weight=item.weight, unit=item.unit, price=item.price) for item in entry.joined]
    return SimpleNamespace(id=identity, line_id=line_id, line_ids=line_ids, cells=cells, label=entry.label, code=entry.code, mark=entry.mark, money_off=False,
                           worked=None, joined=joined, page=entry.page)


def adapt_base(table, maps):
    """One item table in Record's shape with no roles yet (P4): `SimpleNamespace(id, page, pages, source="item_engine", header_rows, rows, roles, spans)`; None when
    none of its rows is on a page Record reads as native text. `order` is each page's evidence lines in order, for the spans of a part's rows."""
    rows = [adapt_row(table, entry, table.columns, maps[entry.page]) for entry in table.rows if entry.page in maps]
    if not rows:
        return None
    first = next((row.line_id for row in rows if row.line_id), "")
    mapping = maps[table.pages[0]] if table.pages[0] in maps else maps[rows[0].page]
    return SimpleNamespace(id=table.id, page=rows[0].page, pages=sorted({row.page for row in rows}), source="item_engine",
                           header_rows=[adapt_header(table, table.columns, mapping, first)], rows=rows, spans=spans_of(rows, maps), roles={},
                           order={number: list(maps[number].order) for number in sorted({row.page for row in rows})})


def adapted_table(base, table, found, worked):
    """The base table's rows that `table` (the part's own rows of it) keeps, with the roles by cell index, each row's `money_off` and its `worked` line total."""
    rows = []
    for entry in table.rows:
        identity = f"{table.id}-row-{entry.row}"
        row = next((row for row in base.rows if row.id == identity), None)
        if row is not None:
            rows.append(SimpleNamespace(**{**vars(row), "money_off": bool(money_off(entry, found)), "worked": worked.get(identity)}))
    if not rows:
        return None
    pages = sorted({row.page for row in rows})
    order = {number: base.order[number] for number in pages}
    spans = spans_of(rows, {number: SimpleNamespace(order=order[number]) for number in pages})
    return SimpleNamespace(**{**vars(base), "page": rows[0].page, "pages": pages, "rows": rows, "spans": spans, "order": order,
                              "roles": {number: found.roles[column.id] for number, column in enumerate(table.columns, 1)}})


# --- Deciding a reading --------------------------------------------------------------------------------------------------

def build(raw, base, lines_of, line_pages, currency):
    """Decide the roles of every table of `raw` (the whole file's reading, or one part's), move the tables with no line total among the other tables and adapt the
    rest. The targets are the reading's own anchors."""
    targets = targets_of(raw.anchors)
    tables, roles, guesses, worked, moved, number = [], [], [], {}, [], 1
    for table in raw.tables:
        found = decide(table, targets, currency, number)
        number += len(table.rows)
        if found is None:
            moved.append(table)
            continue
        tables.append(table)
        roles.append(found[0])
        worked.update(found[1])
        guesses += found[2]
    adapted = []
    for table, found in zip(tables, roles):
        made = adapted_table(base[table.id], table, found, worked) if table.id in base else None
        if made is not None:
            adapted.append(made)
    pages = {page for table in tables for page in table.pages}
    reading = replace(raw, tables=tables, other_tables=[*raw.other_tables, *moved], unplaced=[line for line in raw.unplaced if line.page in pages],
                      pages_without_tables=sorted(set(raw.pages_without_tables) | ({page for table in moved for page in table.pages} - pages)))
    return ItemTables(reading, roles, adapted, guesses, [guess.text for guess in guesses], {row.page for table in adapted for row in table.rows}, line_pages, lines_of,
                      worked, raw, base, currency)


# --- Entry point ---------------------------------------------------------------------------------------------------------

def read(evidence, currency=None):
    """Read a saved PDF reading (`PDFResult`) into item tables, their column roles and Record's adapted tables. `currency` (an ISO code, None for two decimals)
    decides which whole-number columns are money (OD-9); the targets are the file's own anchors, so a file of several receipts is judged per part by `for_lines`."""
    prepared = item_tables.prepare(evidence)
    raw = item_tables.read(evidence, prepared_pages=prepared)
    lines_of, line_pages = evidence_index(evidence)
    maps = {page.number: PageMap(page) for page in evidence.pages if page.method == "embedded_text" and page.layout is not None and native_page(page)}
    base = {table.id: made for table in raw.tables if (made := adapt_base(table, maps)) is not None}
    return replace(build(raw, base, lines_of, line_pages, currency), evidence=evidence, maps=maps, prepared=prepared)


def for_lines(items, line_ids, currency=None):
    """What lies in one part of a file (plan P4): the rows whose evidence line is in `line_ids`, and the anchors, after-total lines, unplaced lines and the pages
    without a table of those lines; the roles and worked-out totals are decided again on the part's own rows and anchors. A table a split cuts gives each part
    its own rows (FR-167). `currency` None keeps the one `read` was given."""
    ids = set(line_ids)
    mine = lambda *layout: any(items.lines_of.get(line, line) in ids for line in layout)  # noqa: E731
    raw, base = items.raw, items.base
    if items.evidence is not None:  # The part is read on its own lines: its total closes its receipt, another part's never does (FR-167).
        raw = item_tables.read(items.evidence, mine, items.prepared)
        base = {table.id: made for table in raw.tables if (made := adapt_base(table, items.maps)) is not None}
    tables = []
    for table in raw.tables:
        rows = [row for row in table.rows if mine(*(line for line in row.line_ids if line not in {item.line_id for item in row.joined}))]
        if rows:
            tables.append(replace(table, rows=rows, pages=sorted({row.page for row in rows})))
    pages = {page for page in (page_number(line_id) for line_id in ids) if page is not None}
    read_pages = set(raw.line_pages.values())
    held = {page for table in tables for page in table.pages}
    part = replace(raw, tables=tables, other_tables=[table for table in raw.other_tables if any(mine(*row.line_ids) for row in table.rows)],
                   anchors=[anchor for anchor in raw.anchors if mine(anchor.line_id)], unplaced=[line for line in raw.unplaced if mine(line.line_id)],
                   after_total=[line for line in raw.after_total if mine(line)],
                   # A page of the part with no row of its own is a page with no item table for it, even where another part's table is printed (FR-164).
                   pages_without_tables=sorted(page for page in pages & read_pages if page not in held),
                   line_pages={line: page for line, page in raw.line_pages.items() if mine(line)})
    return replace(build(part, base, items.lines_of, items.line_pages, items.currency if currency is None else currency), evidence=items.evidence, maps=items.maps, prepared=items.prepared)


def split_anchors(items):
    """The engine's summary anchors for the invoice split rule (plan P8.2): {evidence line id holding an anchor's label: [("amount_due", value), ...]}. An
    invoice's total and balance due are what it asks to be paid, so `bill_split.bill_parts` counts either as an amount due."""
    found = {}
    for anchor in items.reading.anchors:
        if anchor.kind in ("total", "balance_due") and numeric(anchor.token):
            found.setdefault(items.lines_of.get(anchor.line_id, anchor.line_id), []).append(("amount_due", magnitude(anchor.token)))
    return found


__all__ = ["GUESS_KINDS", "ITEM_COLUMN", "ItemTables", "Guess", "LINE_TOTAL_WORKED_OUT", "Roles", "UNCLASSIFIED_ROW", "Worked", "for_lines", "money_off", "read",
           "signed", "split_anchors"]
