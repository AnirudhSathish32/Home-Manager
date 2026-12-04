"""What an investment statement's printed columns mean (specs/pdf-table-engine-investments FR-182 - FR-185, FR-187, FR-193; plan P4, P9).

`read` takes a saved PDF reading, finds its holding tables and summary anchors with `documents/holding_tables`, decides each candidate table's column roles from the
printed numbers alone, chooses the holdings table among the tables that add up, reads the summary block's this-period column, decides the ending value and cash printed
apart, and hands Record the holding tables in the shape the pay stub, bill and receipt adapters make. It is pure and deterministic like the engine: no store, model,
network, clock or randomness. Money stays exact `Decimal` (the engine's tokens) until Record turns it into minor units.

Roles, in the spec's order (FR-182). (a) Quantity, price and value: three columns where, on every row printing all three, the value lies within the range the printed
price's rounding allows, `q x (p -/+ up/2) -/+ minor/2`, or the same with the product divided by 100, decided per row (a table mixing shares and bonds is read); which of
the pair is the quantity is G1 (a quantity or price heading, else the column printing two or more decimals everywhere is the price when the other has a value with fewer,
else the left one). When several triples hold, G18: the one whose value also adds up to a target, else the one whose value is the minuend of a cost and gain pair; the
other triple's middle column is a unit cost. (b) Value: the column whose amounts add up exactly to a target (the printed holdings total, the ending value less accrued
interest, and that less each cash printed apart). (c) Cost basis and gain: two other columns where value - first = second on every row printing all three; the one
holding a negative amount is the gain, else the headings, else the left one is the cost basis and a `Guess` says so; with no gain column, a column is the cost basis
only under a cost heading. (d) Headings break a tie and are the only guide when (a) - (c) decide nothing. (e) One amount column is the value. Two columns that both add
up and no heading separates are guessed: the right-most is the value. Every other column is `other` and never money.

Tables (FR-183). The candidates whose value column adds up to a target compete (any candidate, when only one exists): the one with a quantity x price column wins, else the
one the model's rows cite (`choose`), else the first in reading order with a `Guess`. The others become other tables, named by their title. `for_lines` re-reads one part of
a file on its own lines and decides everything again on the part's own rows and anchors (FR-193), exactly as `receipt_tables.for_lines` does. `account_parts` is the split
rule (P9): pure, on the saved reading and the evidence lines.
"""

from dataclasses import dataclass, field, replace
from decimal import Decimal
from itertools import combinations
import re
from types import SimpleNamespace
from typing import NamedTuple

from ..core.money import EXPONENTS
from ..documents import holding_tables
from ..documents.holding_tables import COST_HEADS, GAIN_HEADS, PRICE_HEADS, QUANTITY_HEADS, THIS_PERIOD_HEADS, VALUE_HEADS, OtherTable
from ..documents.layout_context import native_page
from .paystub_tables import PageMap, adapt_header, cell_of, evidence_index, page_number, spans_of

VALUE_COLUMN = "value_column"
COST_COLUMN = "cost_column"
HOLDINGS_TABLE = "holdings_table"
UNCLASSIFIED_ROW = "unclassified_row"
GUESS_KINDS = (VALUE_COLUMN, COST_COLUMN, HOLDINGS_TABLE, UNCLASSIFIED_ROW)  # FR-199: each adds to `guesses` by kind in the eval.
ROLES = ("quantity", "price", "value", "cost_basis", "gain", "other")
CLASS_WORDS = {"quantity": QUANTITY_HEADS, "price": PRICE_HEADS, "value": VALUE_HEADS, "cost_basis": COST_HEADS, "gain": GAIN_HEADS}
UNIT_COST = re.compile(r"(?<![a-z])(?:unit|avg|average)\s+cost(?![a-z])|cost\s*(?:per|/)\s*(?:share|unit)", re.IGNORECASE)  # A unit cost is no cost basis.


# --- Contracts (plan P2) -------------------------------------------------------------------------------------------------

@dataclass
class Roles:
    table_id: str
    roles: dict[str, str]  # Column id to quantity, price, value, cost_basis, gain or other (the symbol column is other).
    decided_by: dict[str, str]  # Column id to product, sum, arithmetic, heading, single or guess (a column that is `other` has none).
    per_100: dict[str, bool] = field(default_factory=dict)  # `<table>-row-<r>` of a row printing quantity, price and value to whether its value is per 100.


@dataclass
class Guess:
    kind: str  # value_column, cost_column, holdings_table or unclassified_row (`GUESS_KINDS`)
    page: int
    table_id: str | None
    text: str  # The note shown with the record.


@dataclass
class Candidate:
    """A holding table with the roles the numbers decided, before FR-183's choice."""
    table: holding_tables.HoldingTable
    roles: Roles | None  # None: the table has no value column, so it is another table.
    guesses: list[Guess] = field(default_factory=list)
    product: bool = False  # Its roles come from a quantity x price column (FR-182 a).
    sums: bool = False  # Its value column adds up to a target (FR-182 b).


@dataclass
class Summary:
    ending: holding_tables.Anchor | None = None  # The ending-value anchor used (FR-187).
    ending_value: Decimal | None = None
    ending_others: list[holding_tables.Anchor] = field(default_factory=list)  # Ending-value anchors printing a different value.
    holdings_total: holding_tables.Anchor | None = None
    accrued: holding_tables.Anchor | None = None
    accrued_value: Decimal | None = None
    cash_anchors: list[holding_tables.Anchor] = field(default_factory=list)
    block: holding_tables.SummaryBlock | None = None
    this_period: str | None = None  # The block's column the amounts are read from (FR-184).
    periods: dict[int, str] = field(default_factory=dict)  # Anchor order to the this-period column of the block holding it.
    sections: list[holding_tables.Section] = field(default_factory=list)


@dataclass
class BlockAmounts:
    """The summary block's amounts in its this-period column (FR-184): beginning value, signed flows, change in value and ending value; None where not printed."""
    beginning: Decimal | None
    flows: list[Decimal]
    change: Decimal | None
    ending: Decimal | None


@dataclass
class Holdings:
    reading: holding_tables.HoldingReading  # `tables` holds the holdings tables only; the losers and tables with no value column are in `other_tables`.
    roles: list[Roles]  # One per holdings table, in the same order.
    candidates: list[Candidate] = field(default_factory=list)
    adapted: list = field(default_factory=list)  # `reading.tables` in Record's table shape (P4), on the pages Record can read; roles by cell index.
    guesses: list[Guess] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # The guesses' texts and the ending value's, in order.
    engine_pages: set[int] = field(default_factory=set)  # Pages holding an adapted table: Record takes its cells there.
    line_pages: set[int] = field(default_factory=set)  # Pages that have evidence lines.
    lines_of: dict[str, str] = field(default_factory=dict)  # A layout line id to the evidence line id that holds its words.
    summary: Summary = field(default_factory=Summary)
    cash_apart: holding_tables.Anchor | None = None  # A cash anchor outside every table recorded as a holding (FR-187, OD-9).
    raw: holding_tables.HoldingReading | None = None  # What the reader found before any role was decided: `choose` decides again on it.
    base: dict = field(default_factory=dict)  # Table id to its adapted table before roles.
    pages: set[int] = field(default_factory=set)  # The pages of the file or part this reading is of.
    currency: str | None = None
    evidence: object = None  # The saved reading `read` was given: `for_lines` reads a part of it again on the part's own lines (FR-193).
    maps: dict = field(default_factory=dict)  # Page number to its `PageMap`, for adapting a part's own tables.
    prepared: list | None = None  # `holding_tables.prepare(evidence)`: the pages tokenized once, taken again by every part.


class Part(NamedTuple):
    first_line_id: str
    last_line_id: str
    last_four: str | None
    pages: list


@dataclass
class AccountParts:
    parts: list  # `Part`s in file order; one part when the file holds one account or the split is uncertain.
    certain: bool = True
    reason: str | None = None  # The review issue text of an uncertain split (FR-193).
    household: OtherTable | None = None


# --- Numbers --------------------------------------------------------------------------------------------------------------

def signed(token):
    """A cell's amount with its printed sign (a minus or parentheses)."""
    if token.kind == "integer":
        return Decimal(token.value)
    return -token.value[0] if token.value[1] == "minus" else token.value[0]


def places_of(token):
    return max(-signed(token).as_tuple().exponent, 0)


def minor_of(currency):
    return Decimal(1).scaleb(-EXPONENTS.get(currency, 2) if currency else -2)


def within(quantity, price, places, value, minor, per_100):
    """FR-182 (a): value within `q x (p -/+ up/2) -/+ minor/2`, or the same with the product divided by 100."""
    half = Decimal(1).scaleb(-places) / 2
    scale = Decimal(100) if per_100 else Decimal(1)
    low, high = quantity * (price - half) / scale, quantity * (price + half) / scale
    return min(low, high) - minor / 2 <= value <= max(low, high) + minor / 2


def row_kind(quantity, price, price_places, value, minor):
    """Per share first; per 100 only when per share fails (decided per row, FR-182 a): "share", "100" or None."""
    if within(quantity, price, price_places, value, minor, False):
        return "share"
    return "100" if within(quantity, price, price_places, value, minor, True) else None


# --- Headings -------------------------------------------------------------------------------------------------------------

def head_class(column):
    """What the heading words over a column say it is (quantity, price, value, cost_basis, gain), `other` for a unit cost, else None: the longest phrase of the lists
    found as whole words in the heading; two classes of the same length say nothing."""
    text = " ".join(column.labels).lower()
    if UNIT_COST.search(text):
        return "other"
    found = []
    for name, phrases in CLASS_WORDS.items():
        for phrase in phrases:
            if re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text):
                found.append((len(phrase), name))
    if not found:
        return None
    best = max(length for length, _ in found)
    names = {name for length, name in found if length == best}
    return names.pop() if len(names) == 1 else None


def decimals(values):
    return [places_of(token) for token in values]


def pair_order(first, second, tokens, heads):
    """G1: (quantity, price) of a pair of columns, `first` being the left one: a quantity or price heading decides; else the column printing two or more decimals everywhere
    is the price when the other has a value with fewer; else the left one is the quantity."""
    one = (heads[first] == "quantity") + (heads[second] == "price")
    two = (heads[second] == "quantity") + (heads[first] == "price")
    if one != two:
        return (first, second) if one > two else (second, first)
    places = {first: decimals(tokens[first].values()), second: decimals(tokens[second].values())}
    full = {column: bool(found) and min(found) >= 2 for column, found in places.items()}
    few = {column: bool(found) and min(found) < 2 for column, found in places.items()}
    if full[first] and few[second] and not (full[second] and few[first]):
        return second, first
    if full[second] and few[first] and not (full[first] and few[second]):
        return first, second
    return first, second


# --- Roles of one table (FR-182) ---------------------------------------------------------------------------------------------

def cost_pair(columns, value, vals):
    """The first two columns (left to right) with `value - first = second` on every row printing all three (and at least one), else None."""
    for first, second in combinations(columns, 2):
        rows = [row for row in vals[value] if row in vals[first] and row in vals[second]]
        if rows and all(vals[value][row] - vals[first][row] == vals[second][row] for row in rows):
            return first, second
    return None


def decide(table, targets, currency):
    """The `Candidate` of one holding table: its roles by FR-182 (a) - (e), the guesses, and whether it has a quantity x price column and adds up to a target."""
    amounts = [column for column in table.columns if column.kind != "text"]
    minor = minor_of(currency)
    tokens = {column.id: {row.row: row.cells[column.id] for row in table.rows if column.id in row.cells} for column in amounts}
    vals = {column: {row: signed(token) for row, token in found.items()} for column, found in tokens.items()}
    heads = {column.id: head_class(column) for column in amounts}
    ids = [column.id for column in amounts]
    sums = {column: sum(found.values(), Decimal(0)) for column, found in vals.items()}
    matches = [column for column in ids if vals[column] and sums[column] in targets]
    guesses, decided = [], {}
    page = table.pages[0]
    # (a) Quantity, price and value.
    triples = []
    for first, second in combinations(ids, 2):
        quantity, price = pair_order(first, second, tokens, heads)
        for value in ids:
            if value in (quantity, price):
                continue
            rows = [row for row in vals[quantity] if row in vals[price] and row in vals[value]]
            kinds = {}
            for row in rows:
                kind = row_kind(vals[quantity][row], vals[price][row], places_of(tokens[price][row]), vals[value][row], minor)
                if kind is None:
                    break
                kinds[row] = kind
            else:
                if rows:
                    triples.append((quantity, price, value))
    chosen = None
    if triples:
        pool = triples
        if len(pool) > 1:
            pool = [triple for triple in pool if triple[2] in matches] or pool
        if len(pool) > 1:
            pool = [triple for triple in pool if cost_pair([column for column in ids if column not in triple], triple[2], vals)] or pool
        chosen = pool[0]
    roles = {column.id: "other" for column in table.columns}
    unit_costs = set()
    if chosen:
        quantity, price, value = chosen
        roles.update({quantity: "quantity", price: "price", value: "value"})
        decided.update({quantity: "product", price: "product", value: "product"})
        unit_costs = {triple[1] for triple in triples if triple[0] == quantity and triple[1] != price}  # G18: the other triple's middle column.
    else:
        # (b) Value by the sum, (d) by a value heading, (e) the one amount column.
        value = None
        if len(matches) == 1:
            value, how = matches[0], "sum"
        elif len(matches) > 1:
            named = [column for column in matches if heads[column] == "value"]
            if len(named) == 1:
                value, how = named[0], "heading"
            else:
                value, how = matches[-1], "guess"
                guesses.append(Guess(VALUE_COLUMN, page, table.id, f"Page {page}: two printed columns add up to the account total; the right-most was taken as the value."))
        else:
            named = [column for column in ids if heads[column] == "value"]
            if len(named) == 1:
                value, how = named[0], "heading"
            elif len(ids) == 1:
                value, how = ids[0], "single"
        if value is None:
            return Candidate(table, None)
        roles[value], decided[value] = "value", how
        for name in ("quantity", "price"):  # (d) G19: the headings are the only guide where (a) decided nothing.
            named = [column for column in ids if column != value and heads[column] == name]
            if len(named) == 1:
                roles[named[0]], decided[named[0]] = name, "heading"
    value = next(column for column, role in roles.items() if role == "value")
    # (c) Cost basis and gain.
    rest = [column for column in ids if roles[column] == "other" and column not in unit_costs]
    pair = cost_pair(rest, value, vals)
    if pair:
        first, second = pair
        negative = [column for column in pair if any(amount < 0 for amount in vals[column].values())]
        if len(negative) == 1:
            gain, how = negative[0], "arithmetic"
            cost = first if gain == second else second
        elif (heads[first] == "cost_basis") + (heads[second] == "gain") != (heads[second] == "cost_basis") + (heads[first] == "gain"):
            first_is_cost = (heads[first] == "cost_basis") + (heads[second] == "gain") > (heads[second] == "cost_basis") + (heads[first] == "gain")
            cost, gain = (first, second) if first_is_cost else (second, first)
            how = "heading"
        else:
            cost, gain, how = first, second, "guess"
            guesses.append(Guess(COST_COLUMN, page, table.id, f"Page {page}: the cost basis column was taken as the left of the two that make the gain."))
        roles[cost], roles[gain] = "cost_basis", "gain"
        decided[cost] = decided[gain] = how
    else:
        for name in ("cost_basis", "gain"):
            named = [column for column in rest if heads[column] == name]
            if len(named) == 1:
                roles[named[0]], decided[named[0]] = name, "heading"
    per_100 = {}
    by_role = {role: column for column, role in roles.items() if role in ("quantity", "price", "value")}
    if len(by_role) == 3:
        quantity, price, value = by_role["quantity"], by_role["price"], by_role["value"]
        for row in vals[quantity]:
            if row in vals[price] and row in vals[value]:
                per_100[f"{table.id}-row-{row}"] = row_kind(vals[quantity][row], vals[price][row], places_of(tokens[price][row]), vals[value][row], minor) == "100"
    return Candidate(table, Roles(table.id, roles, decided, per_100), guesses, chosen is not None, value in matches)


# --- The summary (FR-184, FR-187) -----------------------------------------------------------------------------------------

def this_period_column(block):
    """FR-184: with two or more amount columns, the one headed this period, current period, this statement, month or quarter, else the left-most; the other is other."""
    columns = block.columns
    if len(columns) <= 1:
        return columns[0] if columns else None
    named = [column for column in columns
             if any(re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", head.lower()) for head in block.heads.get(column, []) for phrase in THIS_PERIOD_HEADS)]
    return named[0] if named else columns[0]


def token_of(anchor, periods):
    """The token an anchor's amount is read from: its block's this-period column, else its only token, else the left-most one; None when it has none."""
    column = periods.get(anchor.order)
    if column is not None:
        return anchor.tokens.get(column)
    found = list(anchor.tokens.values())
    if len(found) == 1:
        return found[0]
    return min(found, key=lambda token: token.box[0]) if found else None


def value_of(anchor, periods):
    token = token_of(anchor, periods)
    return signed(token) if token is not None and (token.kind == "integer" or token.value[0] is not None) else None


def flow_value(anchor, periods):
    """FR-184: a flow takes its printed sign; an unsigned withdrawal, distribution, transfer out, fee or charge is money out."""
    token = token_of(anchor, periods)
    if token is None or token.kind != "amount" or token.value[0] is None:
        return None
    magnitude = token.value[0]
    return -magnitude if token.value[1] == "minus" or anchor.direction == "out" and token.value[1] != "plus" else magnitude


def block_amounts(summary):
    """The summary block's amounts in its this-period column (FR-184), or None when no block was read."""
    if summary.block is None:
        return None
    anchors = summary.block.anchors
    beginning = next((value_of(anchor, summary.periods) for anchor in anchors if anchor.kind == "beginning_value"), None)
    change = next((value_of(anchor, summary.periods) for anchor in anchors if anchor.kind == "change_in_value"), None)
    ending = next((value_of(anchor, summary.periods) for anchor in anchors if anchor.kind == "ending_value"), None)
    flows = [value for anchor in anchors if anchor.kind == "flow" and (value := flow_value(anchor, summary.periods)) is not None]
    return BlockAmounts(beginning, flows, change, ending)


def summarise(raw, pages):
    """The part's summary anchors: the block's this-period column, the ending value (the first on the part's first page, else the first in reading order), its repeats, the
    printed holdings total, accrued interest and the cash anchors (FR-187)."""
    house = set(raw.preamble_pages)  # CR1-1: the household page's anchors are its own (household_matches cross-checks them), never an account's.
    blocks = [block for block in raw.blocks if not (block.anchors and all(anchor.page in house for anchor in block.anchors))]
    anchors = [anchor for anchor in raw.anchors if anchor.page not in house]
    periods = {}
    for block in raw.blocks:
        column = this_period_column(block)
        periods.update({anchor.order: column for anchor in block.anchors if column is not None})
    summary = Summary(periods=periods, block=blocks[0] if blocks else None)
    summary.this_period = this_period_column(summary.block) if summary.block else None
    endings = [(anchor, value) for anchor in anchors if anchor.kind == "ending_value" and (value := value_of(anchor, periods)) is not None]
    first_page = min(set(pages) - house, default=None)
    on_first = [item for item in endings if item[0].page == first_page]
    if endings:
        summary.ending, summary.ending_value = (on_first or endings)[0]
        summary.ending_others = [anchor for anchor, value in endings if value != summary.ending_value]
    totals = [anchor for anchor in anchors if anchor.kind == "holdings_total" and value_of(anchor, periods) is not None]
    summary.holdings_total = totals[0] if totals else None
    accrued = [(anchor, value) for anchor in anchors if anchor.kind == "accrued_interest" and (value := value_of(anchor, periods)) is not None]
    if accrued:
        summary.accrued, summary.accrued_value = accrued[0]
    summary.cash_anchors = [anchor for anchor in anchors if anchor.kind == "cash" and value_of(anchor, periods) is not None]
    return summary


def ending_note(summary, periods):
    """FR-187: the note naming every different ending value printed (each as printed, the one used first)."""
    if summary.ending is None or not summary.ending_others:
        return None
    texts, seen = [], []
    for anchor in [summary.ending, *summary.ending_others]:
        value = value_of(anchor, periods)
        if value not in seen:
            seen.append(value)
            texts.append(token_of(anchor, periods).text)
    listed = " and ".join([", ".join(texts[:-1]), texts[-1]] if len(texts) > 2 else texts)
    return f"The ending value is printed as {listed}; {texts[0]}, the first on page {summary.ending.page}, was used."


def targets_of(summary, cash_values):
    """FR-182 b: the printed holdings totals, the ending value less accrued interest, and that less each cash printed apart."""
    found = set()
    if summary.ending_value is not None:
        base = summary.ending_value - (summary.accrued_value or Decimal(0))
        found |= {base, *(base - amount for amount in cash_values)}
    return found


# --- The adapter (plan P4) ------------------------------------------------------------------------------------------------

def adapt_row(table, row, mapping):
    """One engine row as Record's row before its roles are known: cell 0 is the label (the symbol's words left out), then one cell per column in column order, blank when
    the row prints nothing there."""
    identity = f"{table.id}-row-{row.row}"
    label_words = list(row.label_word_ids)
    ordered = [*label_words, *[word for word in row.word_ids if word not in label_words]]
    joined_words = [word for item in row.joined for word in item.word_ids]
    line_ids = mapping.lines([*ordered, *joined_words]) or list(row.line_ids)
    line_id = line_ids[0] if line_ids else ""
    shown = mapping.cites(label_words)
    cells = [cell_of(f"{identity}-cell-0", mapping.line_of.get(label_words[0], line_id) if label_words else line_id, row.label, label_words, mapping, mapping.lines(label_words),
                     shown if len(shown) > 1 else None, native=True)]
    for number, column in enumerate(table.columns, 1):
        token = row.cells.get(column.id)
        words = token.word_ids if token else []
        cells.append(cell_of(f"{identity}-cell-{number}", mapping.line_of.get(words[0], line_id) if words else line_id, token.text if token else "", words, mapping,
                             mapping.lines(words), native=True))
    joined = [SimpleNamespace(line_id=(mapping.lines(item.word_ids) or [item.line_id])[0], word_ids=list(item.word_ids), text=item.text) for item in row.joined]
    return SimpleNamespace(id=identity, line_id=line_id, line_ids=line_ids, cells=cells, label=row.label, symbol=row.symbol, per_100=False, joined=joined,
                           section=row.section, page=row.page)


def adapt_base(table, maps):
    """One holding table in Record's shape with no roles yet: `SimpleNamespace(id, page, pages, source="holding_engine", header_rows, rows, roles, spans)`; None when
    none of its rows is on a page Record reads as native text."""
    rows = [adapt_row(table, row, maps[row.page]) for row in table.rows if row.page in maps]
    if not rows:
        return None
    first = next((row.line_id for row in rows if row.line_id), "")
    mapping = maps[table.pages[0]] if table.pages[0] in maps else maps[rows[0].page]
    return SimpleNamespace(id=table.id, page=rows[0].page, pages=sorted({row.page for row in rows}), source="holding_engine",
                           header_rows=[adapt_header(table, table.columns, mapping, first)], rows=rows, spans=spans_of(rows, maps), roles={},
                           order={number: list(maps[number].order) for number in sorted({row.page for row in rows})})


def adapted_table(base, table, found):
    """The base table's rows that `table` keeps, with each row's `per_100` and the roles by cell index (cell 0 is the label, so the first column is cell 1)."""
    rows = []
    for entry in table.rows:
        identity = f"{table.id}-row-{entry.row}"
        row = next((row for row in base.rows if row.id == identity), None)
        if row is not None:
            rows.append(SimpleNamespace(**{**vars(row), "per_100": found.per_100.get(identity, False)}))
    if not rows:
        return None
    pages = sorted({row.page for row in rows})
    order = {number: base.order[number] for number in pages}
    spans = spans_of(rows, {number: SimpleNamespace(order=order[number]) for number in pages})
    return SimpleNamespace(**{**vars(base), "page": rows[0].page, "pages": pages, "rows": rows, "spans": spans, "order": order,
                              "roles": {number: found.roles[column.id] for number, column in enumerate(table.columns, 1)}})


# --- Deciding a reading ----------------------------------------------------------------------------------------------------

def other_of(table):
    """A holding table that is not the holdings, as an other table: the kind its title gives, else `other`; its total's line is one of its lines."""
    lines = [line for row in table.rows for line in row.line_ids]
    if table.total is not None:
        lines.append(table.total.line_id)
    return OtherTable(table.id, table.kind or "other", table.pages, lines, table.rows, table.columns, table.title, table.total)


def choice(candidates, lines_of, cited):
    """FR-183: (the winner, whether it was a guess) among the candidates whose value column adds up to a target."""
    pool = [item for item in candidates if item.product] or candidates
    if len(pool) == 1:
        return pool[0], False
    if cited:
        named = [item for item in pool if any(lines_of.get(line, line) in cited for row in item.table.rows for line in row.line_ids)]
        if len(named) == 1:
            return named[0], False
        pool = named or pool
    return pool[0], True


def build(raw, base, lines_of, line_pages, pages, currency, cited=None):
    """Decide the roles of every table of `raw` (the whole file's reading, or one part's), choose the holdings table, read the summary and cash printed apart, move the
    tables that aren't holdings among the other tables and adapt the rest."""
    summary = summarise(raw, pages)
    periods = summary.periods
    cash_values = [value_of(anchor, periods) for anchor in summary.cash_anchors]
    targets = {value_of(anchor, periods) for anchor in raw.anchors if anchor.kind == "holdings_total" and value_of(anchor, periods) is not None} | targets_of(summary, cash_values)
    candidates = [decide(table, targets, currency) for table in raw.tables]
    valued = [item for item in candidates if item.roles is not None]
    kept, lost, guesses = list(valued), [], []
    competing = [item for item in valued if item.sums]
    if len(valued) > 1 and len(competing) > 1:
        winner, guessed = choice(competing, lines_of, set(cited or ()))
        lost = [item for item in competing if item is not winner]
        kept = [item for item in valued if item not in lost]
        if guessed:
            page = winner.table.pages[0]
            winner.guesses.append(Guess(HOLDINGS_TABLE, page, winner.table.id, f"Page {page}: more than one printed table adds up to the account total; the first was taken as the holdings."))
    moved = [other_of(item.table) for item in candidates if item.roles is None or item in lost]
    for item in kept:
        guesses += item.guesses
    # Cash printed apart (OD-9): the first cash anchor outside every table such that the table holdings don't make the ending value and with it (and accrued interest) do.
    cash_apart = None
    if summary.ending_value is not None:
        total = Decimal(0)
        for item in kept:
            value = next(column for column, role in item.roles.roles.items() if role == "value")
            total += sum((signed(row.cells[value]) for row in item.table.rows if value in row.cells), Decimal(0))
        goal = summary.ending_value - (summary.accrued_value or Decimal(0))
        cash_apart = next((anchor for anchor in summary.cash_anchors if total != goal and total + value_of(anchor, periods) == goal), None)
    tables = [item.table for item in kept]
    summary.sections = [section for table in tables for section in table.sections]
    adapted = []
    for item in kept:
        made = adapted_table(base[item.table.id], item.table, item.roles) if item.table.id in base else None
        if made is not None:
            adapted.append(made)
    held = {page for table in tables for page in table.pages}
    reading = replace(raw, tables=tables, other_tables=[*raw.other_tables, *moved], unplaced=[line for line in raw.unplaced if line.page in held],
                      pages_without_tables=sorted(set(raw.pages_without_tables) | ({page for table in moved for page in table.pages} - held)))
    notes = [guess.text for guess in guesses]
    if (note := ending_note(summary, periods)) is not None:
        notes.append(note)
    return Holdings(reading, [item.roles for item in kept], candidates, adapted, guesses, notes, {row.page for table in adapted for row in table.rows}, line_pages, lines_of, summary,
                    cash_apart, raw, base, set(pages), currency)


# --- Entry points ----------------------------------------------------------------------------------------------------------

def text_pages(evidence):
    return {page.number for page in evidence.pages if page.method == "embedded_text" and page.layout is not None}


def read(evidence, currency=None):
    """Read a saved PDF reading (`PDFResult`) into holding tables, their column roles, the summary and Record's adapted tables. `currency` (an ISO code, None for two
    decimals) gives the minor unit of FR-182 (a); the targets are the file's own anchors, so a file of several accounts is judged per part by `for_lines`."""
    prepared = holding_tables.prepare(evidence)
    raw = holding_tables.read(evidence, prepared_pages=prepared)
    lines_of, line_pages = evidence_index(evidence)
    maps = {page.number: PageMap(page) for page in evidence.pages if page.method == "embedded_text" and page.layout is not None and native_page(page)}
    base = {table.id: made for table in raw.tables if (made := adapt_base(table, maps)) is not None}
    return replace(build(raw, base, lines_of, line_pages, text_pages(evidence), currency), evidence=evidence, maps=maps, prepared=prepared)


def for_lines(holdings, line_ids, preamble_pages=None, currency=None):
    """What lies in one part of a file (plan P4, FR-193): the part is read again on its own lines only, so its tables, rows, anchors, unplaced lines and pages without a
    table are its own and another part's total never closes its table; the roles, the table choice, the summary and cash printed apart are decided again on them.
    `preamble_pages` are the pages whose rows are the household table (the whole file's, when None); `currency` None keeps the one `read` was given."""
    ids = set(line_ids)
    mine = lambda layout_line: holdings.lines_of.get(layout_line, layout_line) in ids  # noqa: E731
    shown = holdings.reading.preamble_pages if preamble_pages is None else preamble_pages
    raw = holding_tables.read(holdings.evidence, mine, holdings.prepared, list(shown))
    base = {table.id: made for table in raw.tables if (made := adapt_base(table, holdings.maps)) is not None}
    pages = {page for page in (page_number(line_id) for line_id in ids) if page is not None} & text_pages(holdings.evidence)
    return replace(build(raw, base, holdings.lines_of, holdings.line_pages, pages, holdings.currency if currency is None else currency),
                   evidence=holdings.evidence, maps=holdings.maps, prepared=holdings.prepared)


def choose(holdings, cited_line_ids):
    """FR-183: the holdings decided again with the evidence lines the model's holding rows cite: of the tables that add up and have no quantity x price column, the one
    they cite wins (no guess). The reading it is called on is a whole file or one part (`for_lines`)."""
    return replace(build(holdings.raw, holdings.base, holdings.lines_of, holdings.line_pages, holdings.pages, holdings.currency, set(cited_line_ids)),
                   evidence=holdings.evidence, maps=holdings.maps, prepared=holdings.prepared)


# --- Several accounts in one file (FR-193, plan P9) -------------------------------------------------------------------------

def joined(items):
    items = [str(item) for item in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def account_parts(holdings, lines):
    """The accounts of a file (P9), from the saved reading and the evidence `lines` (anything with `.id`, in order). Only when the file prints two or more account key
    lines: pages before the first are the household preamble; a key line opens a block at its page and a page without one continues it; consecutive blocks of one account
    merge when at most one has an ending value or their ending values are equal; two blocks remaining and none uncertain is a certain split. Uncertain (a page printing
    two different last fours, non-adjacent blocks of one account, a block with no holding table or no ending value, two parts of one account): one part with the reason."""
    raw = holdings.raw
    order = [(line.id, page_number(line.id)) for line in lines]
    pages = sorted({page for _, page in order if page is not None})
    first_of, last_of = {}, {}
    for line_id, page in order:
        first_of.setdefault(page, line_id)
        last_of[page] = line_id
    everything = Part(order[0][0] if order else "", order[-1][0] if order else "", raw.keys[0].last_four if raw.keys else None, pages)
    household = next((table for table in raw.other_tables if table.kind == "household"), None)
    if len(raw.keys) < 2 or not pages:
        return AccountParts([everything], True, None, household)
    periods = summarise(raw, set(pages)).periods
    first_key = min(key.page for key in raw.keys)
    blocks, doubled = [], False
    for page in pages:
        if page < first_key:
            continue
        fours = list(dict.fromkeys(key.last_four for key in raw.keys if key.page == page))
        doubled |= len(fours) > 1
        if fours:
            blocks.append({"four": fours[0], "pages": [page]})
        elif blocks:
            blocks[-1]["pages"].append(page)

    def ending_of(block):
        found = [value for anchor in raw.anchors if anchor.page in block["pages"] and anchor.kind == "ending_value" and (value := value_of(anchor, periods)) is not None]
        return found[0] if found else None

    merged = []
    for block in blocks:
        before = merged[-1] if merged else None
        if before is not None and before["four"] == block["four"]:
            ends = [end for end in (ending_of(before), ending_of(block)) if end is not None]
            if len(ends) <= 1 or ends[0] == ends[1]:
                before["pages"] += block["pages"]
                continue
        merged.append(block)
    if len(merged) < 2 and not doubled:
        return AccountParts([everything], True, None, household)
    table_pages = {row.page for table in raw.tables for row in table.rows}
    uncertain = doubled or len({block["four"] for block in merged}) < len(merged) or any(not set(block["pages"]) & table_pages or ending_of(block) is None for block in merged)
    if uncertain:
        fours = list(dict.fromkeys(key.last_four for key in raw.keys))
        if len(fours) == 1:
            fours = [block["four"] for block in blocks]
        key_pages = sorted({key.page for key in raw.keys})
        reason = (f"This statement may hold more than one account (accounts ending {joined(fours)} on page{'s' if len(key_pages) > 1 else ''} {joined(key_pages)}); "
                  "its holdings were read as one account. Check them.")
        return AccountParts([everything], False, reason, household)
    parts = []
    for number, block in enumerate(merged):
        first = order[0][0] if number == 0 else first_of[block["pages"][0]]
        last = order[-1][0] if number == len(merged) - 1 else last_of[block["pages"][-1]]
        parts.append(Part(first, last, block["four"], list(block["pages"])))
    return AccountParts(parts, True, None, household)


def part_line_ids(lines, part):
    """The ids of the evidence `lines` from the part's first line to its last."""
    ids = [line.id for line in lines]
    return ids[ids.index(part.first_line_id):ids.index(part.last_line_id) + 1]


def household_matches(holdings, part, ending):
    """FR-193: the household (preamble) rows that print the part's last four and whose amount equals the part's ending value (a `Decimal`); each match is one more cross-check.
    `part` is a `Part` or a last four. `holdings` is the whole file's reading."""
    four = part.last_four if isinstance(part, Part) else part
    table = next((table for table in holdings.raw.other_tables if table.kind == "household"), None)
    if table is None or four is None or ending is None:
        return []
    found = []
    for row in table.rows:
        digits = re.sub(r"\D", "", row.label)
        amounts = [token for token in row.cells.values() if token.kind in ("amount", "integer") and (token.kind == "integer" or token.value[0] is not None)]
        if re.search(rf"(?<!\d){four}(?!\d)", row.label) or digits.endswith(four):
            if amounts and signed(max(amounts, key=lambda token: token.box[2])) == ending:
                found.append(row)
    return found


__all__ = ["AccountParts", "BlockAmounts", "COST_COLUMN", "Candidate", "GUESS_KINDS", "Guess", "HOLDINGS_TABLE", "Holdings", "Part", "ROLES", "Roles", "Summary", "UNCLASSIFIED_ROW",
           "VALUE_COLUMN", "account_parts", "block_amounts", "choose", "for_lines", "household_matches", "part_line_ids", "read", "signed", "value_of"]
