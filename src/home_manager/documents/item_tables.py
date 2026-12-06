"""Item tables from a saved PDF reading's positioned words (specs/pdf-table-engine-receipts, plan P1 - P3).

`read` takes one saved reading and returns an `ItemReading`. It is pure and deterministic like `table_engine`, `pay_tables` and `charge_tables`: no store, model,
network, clock or randomness, it never opens the PDF, and it imports nothing from `finance/` (nor from `extraction`: `extraction` imports `COUNT_LINE` and
`NOT_CODES` from here). It imports the engine's primitives, the pay engine's helpers and the bill reader's line helpers, none of which is changed (FR-171).

What it finds. An item row starts at a visual line whose first run is text (the label, after an optional product code) and that holds an amount in a later
run (FR-151). A tax-code mark printed beside or joined to the amount (`4.29 BF`, `12.99T`) is the row's mark, never part of the amount or the label; a
product code is a run of at least four digits before the label (decision D-P1). Percentages and numbers joined to a unit word are never money. Columns come from
alignment alone (a whole number and a decimal in one column are one column), headings only label them (FR-152). Count, weight, volume and reference lines,
wrapped labels and side lines under a row join it (FR-153); a line that names a summary amount is an anchor wherever it is printed (FR-154); a line with an
amount after the document's first total is listed apart (decision D-P2); every other label-and-amount line is listed as unplaced (FR-155). A page with a layout
and no item table is listed in `pages_without_tables`; its lines are never unplaced (G7).

Not here (SL-02, `finance/receipt_tables.py`): which column of a table is the line total, the quantity or the unit price (FR-156), money off (FR-157), lines
worked out (FR-163) and the guesses. `ItemReading.tables` holds every table with a numeric column; the role pass may move more of them to `other_tables`.

Receipts that hold several receipts in one file: a total anchor closes the receipt, so the lines that follow it on the same page are listed apart; a page whose
first label-and-amount line is an item row starts a new receipt (decision D-SL1, so FR-167's parts each read their own rows).
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations
import re
from statistics import median

from .charge_tables import PHONE, Cell, extent_of, offset_of, rebuilt, shape, without_phones
from .page_converters import pages_of
from .pay_tables import (
    MAX_OFFSET,  # noqa: F401  (the page offset a continued table may sit at: `offset_of` applies it)
    column_sets,
    group_of,
    heading_runs,
    heads_above,
    key_of,
    line_text,
    readable,
    run_pieces,
    split_tails,
    text_only,
    words_of,
)
from .pdf_layout import visual_box
from .shared_page import SharedPage
from .table_engine import (
    ALIGN,
    ALIGNMENTS,
    CODES,
    LONE_REACH,
    Line,
    PageView,
    Token,
    amount_of,
    choose_alignments,
    edge_of,
    in_zone,
    tokenize_page,
    union,
    zones_between,
)

# --- The fixed word lists (plan P1, P3; documented in docs/documents.md "Receipt and invoice lines from the printed columns") ----------------------------------------------------------------

# FR-154. Whole-label phrases unless the kind is a prefix kind (`PREFIX_KINDS`): lower case, percent tokens, amounts, masked numbers, `$`, `:`, dot leaders and a
# `#` with its number removed (`clean_anchor`).
ANCHOR_WORDS = {
    "information": ("total savings", "you saved", "your savings", "savings", "item count", "total items", "items sold", "number of items"),
    "balance_due": ("balance due", "remaining balance", "balance remaining"),
    "tender": ("visa", "mastercard", "master card", "amex", "american express", "discover", "debit", "credit", "credit card", "cash", "change", "change due",
               "gift card", "ebt", "snap", "paid with", "amount paid", "paid", "payment", "payments", "deposit", "deposits", "tendered"),
    "tip": ("tip", "tips", "tip amount"),
    "gratuity": ("gratuity", "service charge", "auto gratuity", "included gratuity"),
    "subtotal": ("subtotal", "sub total", "sub-total", "merchandise subtotal", "items subtotal", "item subtotal", "order subtotal"),
    "tax": ("tax", "taxes", "sales tax", "total tax", "tax total", "estimated tax", "vat", "gst", "hst", "pst"),
    "order_discount": ("discount", "discounts", "promotion", "promotions", "coupon", "coupons", "promo", "order discount"),
    "summary_charge": ("shipping", "shipping & handling", "shipping and handling", "delivery", "delivery fee", "service fee", "handling", "surcharge", "fee", "fees",
                       "bag fee", "bottle deposit", "crv", "estimated shipping"),
    "total": ("total", "grand total", "order total", "total due", "amount due", "invoice total", "total amount"),
}
PREFIX_KINDS = ("information", "tender")
ORDER = ("information", "balance_due", "tender", "tip", "gratuity", "subtotal", "tax", "order_discount", "summary_charge", "total")  # First match wins.
POSITIONAL = ("order_discount", "summary_charge")  # Anchors only between the first subtotal and the first total (OD-4).
CODED_TAX = re.compile(r"^(?P<code>[a-z0-9]{1,3})\s*=\s*.*\btax\b")
REFERENCE_WORDS = ("regular price", "reg price", "reg", "was", "list price", "orig", "original price", "compare at")  # FR-153, OD-7.
MONEY_OFF_WORDS = ("coupon", "discount", "savings", "you saved", "instant savings", "promo", "markdown")  # FR-157 (the role pass reads it).
NOT_CODES = {"LB", "LBS", "KG", "OZ", "EA", "G", "L", "ML", "QTY", "PC", "PCS"}  # Units printed beside a price, never a tax code.
UNIT_WORDS = frozenset(NOT_CODES | {"GAL"})
NEVER_MARKS = frozenset({"CR", "DR"}) | UNIT_WORDS | CODES

# A line holding only a count and a price each ("9 @ $4.19 ea", "2 @ 1.50", "3 x 0.99 EA"), printed under its item's line.
COUNT_LINE = re.compile(r"\s*(\d+(?:\.\d+)?)\s*(?:@|x|×)\s*\$?\s*(\d[\d,]*\.\d+)\s*(?:ea\.?|each|/\s*ea\.?)?\s*", re.IGNORECASE)
WEIGHT_LINE = re.compile(r"\s*(?P<weight>\d+(?:\.\d+)?)\s*(?P<unit>lb|lbs|kg|g|oz)\s*@\s*\$?(?P<price>\d[\d,]*\.\d+)\s*/\s*(?P=unit)\s*", re.IGNORECASE)
VOLUME_LINE = re.compile(r"\s*(?P<weight>\d+(?:\.\d+)?)\s*(?P<unit>gal|gallons?|l|ltr|litres?|liters?)\s*@\s*\$?(?P<price>\d[\d,]*\.\d+)\s*/\s*(?P=unit)\s*", re.IGNORECASE)
JOINED_MARK = re.compile(r"^(?P<amount>[-(]?\$?[\d,]*\.\d+\)?-?)(?P<mark>[A-Z]{1,3})$")
JOINED_WHOLE = re.compile(r"^(?P<amount>\d+)(?P<mark>[A-Z]{1,3})$")  # `601T`: a whole number (a currency with no minor unit) joined to its mark (FR-151, OD-9).
NOT_WHOLE_MARKS = frozenset({"AM", "PM"})  # `10 AM`, `12PM` are times; a whole number's mark is never one.
CODE_DIGITS = 4  # A leading run of at least this many digits is a product code; a shorter one is label text (D-P1).
MARK_GAP = ALIGN + 0.6  # A mark printed apart sits within this many font sizes of its amount's right edge.
UNDER = 2.5  # A line is directly under a row when its baseline is at most this many font sizes below the row's.


# --- Contracts (plan P2) -----------------------------------------------------------------------------------------------------------------------

@dataclass
class ItemColumn:
    id: str
    align: str  # right, left or centre
    edge: float  # The group's median edge, in the table's first page.
    extent: tuple[float, float]
    zone: tuple[float, float]
    labels: list[str] = field(default_factory=list)  # Heading words over it, top to bottom.
    label_words: list[list[str]] = field(default_factory=list)  # The word ids of each label.
    kind: str = "amount"  # amount, or integer when every value printed in it is a whole number


@dataclass
class Joined:
    kind: str  # wrap, side, count, weight, volume or reference
    line_id: str
    word_ids: list[str]
    text: str
    count: Decimal | None = None  # A count line's count.
    weight: Decimal | None = None  # A weight or volume line's quantity.
    unit: str | None = None  # A weight or volume line's unit, as printed.
    price: Token | None = None  # The price each (count) or per unit (weight, volume), as printed.


@dataclass
class ItemRow:
    page: int
    table_id: str
    row: int  # 1-based among the table's rows in printed order (the adapter's `<table>-row-<r>`).
    line_ids: list[str]  # Its own line, then every joined line in order.
    word_ids: list[str]  # Its own line's words.
    label: str  # Without the code.
    code: str | None
    code_word_ids: list[str]
    mark: str | None
    mark_word_ids: list[str]
    amounts: dict[str, Token]  # Column id to the amount (or whole number) printed there.
    joined: list[Joined] = field(default_factory=list)
    stray: list[Token] = field(default_factory=list)  # Amounts of the line that sit in no column of the table.
    indent: float = 0.0  # How far right of the table's label column the label starts, in font sizes.


@dataclass
class ItemAnchor:
    page: int
    line_id: str
    word_ids: list[str]
    kind: str  # subtotal, tax, tip, gratuity, order_discount, summary_charge, total, tender, balance_due or information
    token: Token  # The line's last amount: its value.
    order: int  # Reading order over the whole reading: 0, 1, 2 ...
    label: str = ""  # The line's label as `clean_anchor` reads it.
    code: str | None = None  # A coded tax line's code (`T = GA TAX ...` is `T`).


@dataclass
class ItemTable:
    id: str  # page-<p>-items-<n>
    pages: list[int]
    label_column: tuple[float, float]
    columns: list[ItemColumn]
    rows: list[ItemRow]
    headings: list[str]  # The text of the heading lines, top to bottom.


@dataclass
class Unplaced:
    page: int
    line_id: str
    text: str


@dataclass
class ItemReading:
    tables: list[ItemTable]
    other_tables: list[ItemTable] = field(default_factory=list)
    anchors: list[ItemAnchor] = field(default_factory=list)
    unplaced: list[Unplaced] = field(default_factory=list)
    after_total: list[str] = field(default_factory=list)  # Line ids of the label-and-amount lines printed after a receipt's total (D-P2).
    pages_without_tables: list[int] = field(default_factory=list)
    line_pages: dict[str, int] = field(default_factory=dict)  # Every saved line id of a page that was read, to its page.


# --- Words -------------------------------------------------------------------------------------------------------------------------------------

def clean_anchor(text):
    """A label for the anchor list (FR-154): lower case; percent tokens, amounts, masked numbers, `$`, `:`, dot leaders and a `#` with its number removed;
    whitespace collapsed."""
    text = text.lower()
    text = re.sub(r"[x*•]*\*+\s?\d+|(?:[x•]+\s?)+\d{4}\b", " ", text)
    text = re.sub(r"\S*%\S*", " ", text)
    text = re.sub(r"#\s*\S*", " ", text)
    text = re.sub(r"(?<![\w.])[-+(]?\$?\d[\d,]*(?:\.\d+)?\)?-?(?![\w])", " ", text)
    text = re.sub(r"\.{2,}|…+|[$:]", " ", text)
    return " ".join(text.split())


def anchor_kind(label):
    """(kind, code) of a summary anchor whose label (before its amount) is this text, else None (FR-154)."""
    text = clean_anchor(label)
    for kind in ORDER:
        for phrase in ANCHOR_WORDS[kind]:
            if text == phrase or kind in PREFIX_KINDS and text.startswith(phrase + " "):
                return kind, None
    coded = CODED_TAX.match(text)
    return ("tax", coded["code"].upper()) if coded else None


def reference_line(label):
    text = clean_anchor(label)
    return any(text == phrase or text.startswith(phrase + " ") for phrase in REFERENCE_WORDS)


def places_of(token):
    """The decimal places an amount is printed with (`41.90` has two, `150` none)."""
    return max(-token.value[0].as_tuple().exponent, 0) if token.kind == "amount" else 0


def makes(product, tokens):
    """Whether the product (a count or weight times a price) rounds half up to within one minor unit of an amount printed in the row."""
    for token in tokens:
        if token.kind != "amount" or token.value[0] is None:
            continue
        unit = Decimal(1).scaleb(-places_of(token))
        if abs(product.quantize(unit, ROUND_HALF_UP) - token.value[0]) <= unit:
            return True
    return False


# --- Lines -------------------------------------------------------------------------------------------------------------------------------------

def split_marks(view, line):
    """A mark joined to its amount (`12.99T`, one word) becomes the amount and the mark, two tokens over the word's two parts: the amount's box ends at its
    own last digit, so the column it sits in is the print's (FR-151). In the line's last run (after the label) a whole number joined to its mark (`601T`)
    splits the same way into an integer and the mark (OD-9); a joined word anywhere else (the label's `12AB`) is text."""
    matrix = view.page.to_preview
    by_id = {piece.id: piece for piece in view.page.pieces}
    changed, runs = False, []
    for number, found in enumerate(line.tokens):
        made = []
        for token in found:
            match = JOINED_MARK.match(token.text) if token.kind == "text" and len(token.word_ids) == 1 else None
            whole = None
            if match is None and number > 0 and number == len(line.tokens) - 1 and token.kind == "text" and len(token.word_ids) == 1:
                whole = JOINED_WHOLE.match(token.text)
                if whole is not None and (whole["mark"] in NEVER_MARKS or whole["mark"] in NOT_WHOLE_MARKS):
                    whole = None
            match = match or whole
            word = by_id.get(token.word_ids[0]) if match else None
            if match is None or word is None or whole is None and amount_of(match["amount"]) in (None, (None, None, None)) or len(word.glyph_boxes or ()) != len(token.text):
                made.append(token)
                continue
            cut = len(match["amount"])
            amount_box = union(visual_box(matrix, box) for box in word.glyph_boxes[:cut])
            mark_box = union(visual_box(matrix, box) for box in word.glyph_boxes[cut:])
            first = (Token("integer", token.word_ids, amount_box, match["amount"], int(match["amount"])) if whole is not None
                     else Token("amount", token.word_ids, amount_box, match["amount"], amount_of(match["amount"])))
            made += [first, Token("text", token.word_ids, mark_box, match["mark"])]
            changed = True
        runs.append(made)
    return rebuilt(line, runs) if changed else line


def merge_units(line):
    """A number directly followed in its run by a unit word (`2.31 lb`, `10.312 GAL`) is label text, never money (FR-151): one text token over both."""
    changed, runs = False, []
    for found in line.tokens:
        merged, index = [], 0
        while index < len(found):
            token, after = found[index], found[index + 1] if index + 1 < len(found) else None
            if token.kind in ("amount", "integer") and after is not None and after.kind == "text" and after.text.upper() in UNIT_WORDS:
                merged.append(Token("text", [*token.word_ids, *after.word_ids], union((token.box, after.box)), f"{token.text} {after.text}"))
                index += 2
                changed = True
            else:
                merged.append(token)
                index += 1
        runs.append(merged)
    return rebuilt(line, runs) if changed else line


@dataclass
class ItemLine(Line):
    """A prepared line that holds whole numbers with a mark (`601 T`, `601T`): `whole` lists those runs' indexes. The tokens stay as printed (`mark_of` reads the
    mark from them); `shaped` reads a whole number and its mark as the lone whole number the shared row shape takes (OD-9)."""
    whole: list[int] = field(default_factory=list)


def whole_with_mark(view, line):
    """The line, as an `ItemLine` when its last run (after the label) is exactly a whole number and a mark printed within `MARK_GAP` of it (one to three capital letters,
    never CR, DR, a unit word, an ISO code or a time of day), else unchanged."""
    runs = [number for number, tokens in enumerate(line.tokens)
            if number > 0 and number == len(line.tokens) - 1 and len(tokens) == 2 and tokens[0].kind == "integer" and tokens[1].kind == "text" and re.fullmatch(r"[A-Z]{1,3}", tokens[1].text)
            and tokens[1].text not in NEVER_MARKS and tokens[1].text not in NOT_WHOLE_MARKS and tokens[1].box[0] - tokens[0].box[2] <= view.size * MARK_GAP]
    return ItemLine(line.index, line.words, line.runs, line.tokens, line.led_by_text, runs) if runs else line


def shaped(line):
    """The line the row shape reads: a whole number's mark leaves its run, so the run holds the lone whole number (`cells_of`, shared with the bill reader and
    unchanged)."""
    if not isinstance(line, ItemLine) or not line.whole:
        return line
    return rebuilt(line, [tokens[:1] if number in line.whole else tokens for number, tokens in enumerate(line.tokens)])


def prepared(view, line):
    return whole_with_mark(view, split_tails(without_phones(merge_units(split_marks(view, line)))))


def value_token(line):
    """The line's value (FR-154): its last amount, or last whole number standing alone in a run after the label; None when it prints neither."""
    found = None
    for number, tokens in enumerate(line.tokens):
        for token in tokens:
            if readable(token) or token.kind == "integer" and number > 0 and len(tokens) == 1:
                found = token
    return found


def label_before(line, token):
    before = []
    for word in line.words:
        if word.id == token.word_ids[0]:
            break
        before.append(word.text)
    return " ".join(before)


def classify(line, above):
    """(class, data) of a line, first match wins (P3): count, weight or volume (`data` the match), reference, anchor ((kind, code, label, token)), row
    ((label, label word ids, cells)) or text. Whether a count or reference line sits under a row, and the positional kinds, are settled by the page pass."""
    text = line_text(line)
    for name, form in (("count", COUNT_LINE), ("weight", WEIGHT_LINE), ("volume", VOLUME_LINE)):
        found = form.fullmatch(text)
        if found:
            return name, found
    token = value_token(line)
    if token is not None:
        label = label_before(line, token)
        if above in ("row", "count", "weight", "volume", "reference") and reference_line(label):
            return "reference", token
        found = anchor_kind(label)
        if found:
            return "anchor", (found[0], found[1], clean_anchor(label), token)
    cut = shape(shaped(line))
    if cut and any(cell.kind in ("amount", "integer") for cell in cut[2]):
        return "row", cut
    return "text", None


@dataclass
class Page:
    number: int
    view: PageView
    lines: list
    klass: dict  # line index -> [class, data]
    segment: int = 0
    owned: set | None = None  # The indexes of the lines a part reading keeps (`read(result, keep)`); None keeps every line.


def settle(pages):
    """The document-level rules of P3: which receipt each page belongs to, the positional anchor kinds (OD-4) and the lines after a total (D-P2).
    A total anchor closes the receipt: the label-and-amount lines after it on its page are `after_total`; a page whose first row-or-anchor line is an item row
    starts a new receipt (D-SL1). A part reading (`Page.owned`) settles on its own lines alone: another part's total closes nothing in it, and its positional
    anchors are decided on its own subtotal, total and order, never on the whole file's (FR-167). A part with a subtotal and no total (its total lies in the next
    part, as an invoice's page 2 does when the page after it prints the amount due) keeps the positional anchors printed after its subtotal."""
    segment, closed = 0, False
    ours = lambda page, index: page.owned is None or index in page.owned  # noqa: E731
    part = any(page.owned is not None for page in pages)
    for page in pages:
        if page.owned is not None and not page.owned:  # None of this page is the part's: a receipt of its own, as far as the part goes.
            page.segment = -page.number
            continue
        first = next((name for index in sorted(page.klass) if ours(page, index) for name in [page.klass[index][0]] if name in ("anchor", "row")), None)
        if closed and first == "row":
            segment, closed = segment + 1, False
        page.segment = segment
        closed = closed or any(name == "anchor" and data[0] == "total" for index, (name, data) in page.klass.items() if ours(page, index))
    for number in {page.segment for page in pages}:
        group = [page for page in pages if page.segment == number]
        events = [(page.number, index, page.klass[index]) for page in group for index in sorted(page.klass) if ours(page, index)]
        position = {(page, index): order for order, (page, index, _) in enumerate(events)}

        def first_of(kind, events=events, position=position):
            return next((position[(page, index)] for page, index, (name, data) in events if name == "anchor" and data[0] == kind), None)

        subtotal, total = first_of("subtotal"), first_of("total")
        for page, index, entry in events:
            name, data = entry
            here = position[(page, index)]
            if name == "anchor" and data[0] in POSITIONAL:
                if total is None:
                    valid = part and subtotal is not None and subtotal < here
                elif here > total:
                    valid = False
                elif subtotal is not None and subtotal < total:
                    valid = subtotal < here
                else:
                    valid = not any(other == "row" and here < position[(p, i)] < total for p, i, (other, _) in events)
                if not valid:
                    entry[0], entry[1] = _row_or_text(next(item for item in group if item.number == page).lines[index])
        total = first_of("total")  # Positional kinds that became rows are not totals; recomputed for the lines after the total.
        if total is not None:
            for page, index, entry in events:
                if entry[0] == "row" and position[(page, index)] > total:
                    entry[0], entry[1] = "after_total", entry[1]


def _row_or_text(line):
    cut = shape(shaped(line))
    return ("row", cut) if cut and any(cell.kind in ("amount", "integer") for cell in cut[2]) else ("text", None)


# --- Tables ------------------------------------------------------------------------------------------------------------------------------------

@dataclass
class Builder:
    """A table being read: it may take rows from later pages."""
    id: str
    size: float
    head_runs: list  # (text, box, word ids) of the heading lines' runs, top to bottom.
    headings: list[str]
    heading_words: set
    entries: list = field(default_factory=list)
    members: dict = field(default_factory=dict)  # column key -> [(token, page offset)]
    kinds: dict = field(default_factory=dict)  # column key -> "amount" (every group is one kind: integers and decimals share a column)
    aligns: dict = field(default_factory=dict)
    comps: set = field(default_factory=set)  # The column sets of the page being read that its rows use.
    label_lefts: list = field(default_factory=list)
    pages: list = field(default_factory=list)
    frame: dict = field(default_factory=dict)  # column key -> {alignment: edge} in the first page's frame, while the table is open.


def finish_columns(builder, ids):
    """The builder's columns left to right with zones and heading labels, in the first page's frame."""
    keys = sorted(builder.members, key=lambda key: sum(extent_of(builder, key)) / 2)
    extents = [extent_of(builder, key) for key in keys]
    centres = [sum(extent) / 2 for extent in extents]
    gaps = [right - left for left, right in zip(centres, centres[1:])]
    zones = zones_between(extents, median(gaps) / 2 if gaps else builder.size * LONE_REACH)
    columns = []
    for key, extent, zone in zip(keys, extents, zones):
        align = builder.aligns[key]
        edge = median(edge_of(token.box, align) - offset for token, offset in builder.members[key])
        named = [(text, words) for text, box, words in builder.head_runs if in_zone(box, zone)]
        kind = "integer" if all(token.kind == "integer" for token, _ in builder.members[key]) else "amount"
        columns.append(ItemColumn(f"{builder.id}-column-{len(columns) + 1}", align, edge, extent, zone, [text for text, _ in named], [words for _, words in named], kind))
        ids[key] = columns[-1].id
    return columns


def finish(builder, view_of):
    """A builder's ItemTable (plan P2)."""
    ids = {}
    columns = finish_columns(builder, ids)
    rows = []
    for number, entry in enumerate(builder.entries, 1):
        view = view_of[entry["page"]]
        own = view.lines(entry["word_ids"])
        joined = entry["joined"]
        line_ids = list(dict.fromkeys([*own, *(item.line_id for item in joined)]))
        cells = {ids[key]: cell for key, cell in entry["keys"].items()}
        rows.append(ItemRow(entry["page"], builder.id, number, line_ids, entry["word_ids"], entry["label"], entry["code"], entry["code_word_ids"], entry["mark"],
                            entry["mark_word_ids"], {column: cell.token for column, cell in cells.items()}, joined, entry["stray"], entry["indent"]))
    lefts = builder.label_lefts
    return ItemTable(builder.id, builder.pages, (min(lefts) if lefts else columns[0].zone[0], columns[0].zone[0]), columns, rows, builder.headings)


def inside(cell, groups):
    """The one column group the cell printed mostly inside (its edge did not line up with the group's), else None."""
    token = cell.token
    width = max(token.box[2] - token.box[0], 1e-9)
    found = [gid for gid, group in groups.items() if (min(token.box[2], group.extent[1]) - max(token.box[0], group.extent[0])) / width >= 0.5]
    return found[0] if len(found) == 1 else None


def code_and_label(line, label, label_ids):
    """(code, code word ids, label without the code): a first word of at least four digits with label text after it is the product code (D-P1)."""
    words = label.split()
    first = line.runs[0][0] if line.runs and line.runs[0] else None
    if first is not None and len(words) > 1 and words[0] == first.text and re.fullmatch(r"\d+", first.text) and len(first.text) >= CODE_DIGITS and first.id in label_ids:
        return first.text, [first.id], " ".join(words[1:])
    return None, [], label


def mark_of(view, line, cell):
    """(mark, word ids) printed right after the row's last amount: a token of one to three capital letters in the same run, within a character of the amount's
    edge (FR-151); never CR, DR, a unit word or an ISO code."""
    for tokens in line.tokens:
        for position, token in enumerate(tokens):
            if token is cell.token or token.word_ids == cell.token.word_ids and token.kind == cell.token.kind and token.box == cell.token.box:
                after = tokens[position + 1] if position + 1 < len(tokens) else None
                if (after is not None and after.kind == "text" and re.fullmatch(r"[A-Z]{1,3}", after.text) and after.text not in NEVER_MARKS
                        and after.box[0] - token.box[2] <= view.size * MARK_GAP):
                    return after.text, after.word_ids
    return None, []


def number_of(token):
    """The exact value of an amount or integer token, None when its word is unreadable."""
    return Decimal(token.value) if token.kind == "integer" else token.value[0]


def proven_rates(cells, assigned):
    """The two lone cells of a row (printed in no column: no heading, and no other row aligned with them) that are its quantity and its unit price, else None. Only
    the product proves it (FR-156 a without headings, CR1-3): quantity × unit price, rounded half up to the decimal places the row's line total prints, equals an
    amount the row prints in a column, and no other pair of lone cells and column amounts does. `assigned`: the ids of the row's cells that sit in a column."""
    lone = [cell for cell in cells if id(cell) not in assigned and (number_of(cell.token) or 0) > 0]
    totals = [cell for cell in cells if id(cell) in assigned and (number_of(cell.token) or 0) > 0]
    found = []
    for first, second in combinations(lone, 2):
        product = number_of(first.token) * number_of(second.token)
        for total in totals:
            target = number_of(total.token)
            if product.quantize(Decimal(1).scaleb(min(target.as_tuple().exponent, 0)), ROUND_HALF_UP) == target:
                found.append((first, second))
    return found[0] if len(found) == 1 else None


def read_page(page, previous, made, serial, anchors, after_total):
    """One page: its anchors, after-total lines, tables and unplaced lines. Returns (tables still open, the page's unplaced lines)."""
    number, view, lines, klass = page.number, page.view, page.lines, page.klass
    tolerance = view.size * ALIGN
    consumed = {index for index, (name, _) in klass.items() if name in ("anchor", "after_total", "count", "weight", "volume", "reference")}
    rows = [line for line in lines if klass[line.index][0] == "row"]
    attached = {index for line in rows for index in heads_above(lines, consumed, line.index)}

    def line_id_of(line):
        return (view.lines([line.words[0].id]) or [""])[0]

    for line in lines:
        name, data = klass[line.index]
        if name == "anchor":
            kind, code, label, token = data
            anchors.append(ItemAnchor(number, line_id_of(line), [word.id for word in line.words], kind, token, 0, label, code))
        elif name == "after_total":
            after_total.append(line_id_of(line))

    def supported(members, alignment, centre):
        first = min(members)
        return 1 if any(index < first and any(abs(edge_of(union(view.box[word.id] for word in piece), alignment) - centre) <= tolerance
                                              for run in lines[index].runs for piece in [run, *run_pieces(view, run)]) for index in attached) else 0

    flat = [(line.index, cell) for line in rows for cell in klass[line.index][1][2] if cell.kind in ("amount", "integer")]
    entries = [(cell.token, index) for index, cell in flat]
    groups, group_of_cell = {}, {}
    for alignment, local in choose_alignments(entries, tolerance, supported):
        gid = len(groups)
        groups[gid] = group_of(entries, local, alignment)
        group_of_cell.update({id(flat[item][1]): gid for item in local})
    for line in rows:  # A quantity and a unit price printed with no heading and no row aligned with them: a column each, when the row's own product proves it.
        cells = [cell for cell in klass[line.index][1][2] if cell.kind in ("amount", "integer")]
        assigned = {id(cell) for cell in cells if group_of_cell.get(id(cell)) is not None or inside(cell, groups) is not None}
        for cell in proven_rates(cells, assigned) or ():
            gid = len(groups)
            groups[gid] = group_of([(cell.token, 0)], [0], ALIGNMENTS[0])
            group_of_cell[id(cell)] = gid
    slots = {}
    for line in rows:
        placed, stray = {}, []
        for cell in klass[line.index][1][2]:
            if cell.kind not in ("amount", "integer"):
                continue
            gid = group_of_cell.get(id(cell))
            if gid is None:
                gid = inside(cell, groups)
            if gid is None or gid in placed:
                stray.append(cell.token)
            else:
                placed[gid] = cell
        slots[line.index] = (placed, stray)
    sets = column_sets({index: (placed, stray) for index, (placed, stray) in slots.items()})
    kinds = {gid: "amount" for gid in groups}

    def repeats(line, builder):
        """Whether a heading line only repeats the open table's own: its words are the table's, and the row after it prints in the table's columns."""
        if not words_of([line]) <= builder.heading_words:
            return False
        after = next((item.index for item in rows if item.index > line.index), None)
        return after is None or not slots[after][0] or bool({sets[gid] for gid in slots[after][0]} & builder.comps)

    cur, mapping, offset = None, None, 0.0
    last = None  # (entry, line index): the row a joined line may belong to.
    pending, held = [], []
    first = next((line.index for line in rows if slots[line.index][0]), None)
    if first is not None:
        for builder in reversed(previous):
            matched = offset_of(builder, groups, kinds, list(slots[first][0]), view.size)
            if matched:
                cur, (offset, mapping) = builder, matched
                cur.comps = {sets[gid] for gid in mapping if gid in sets}
                previous.remove(builder)
                break

    def close():
        nonlocal cur, mapping, offset, last
        cur, mapping, offset, last = None, None, 0.0, None

    def under_last(line):
        """The open row the line is directly under (the next line, no more than `UNDER` font sizes below), else None."""
        if last is None or line.index != last[1] + 1:
            return None
        return last[0] if view.row_baseline[line.index] - view.row_baseline[last[1]] <= view.size * UNDER else None

    for line in lines:
        index = line.index
        name, data = klass[index]
        if name in ("anchor", "after_total"):
            last = None
            continue
        if name in ("count", "weight", "volume", "reference"):
            entry = under_last(line)
            joined = None if entry is None else join_line(view, line, name, data, entry, line_id_of(line))
            if joined is not None:
                entry["joined"].append(joined)
                last = (entry, index)
            else:
                held.append(Unplaced(number, line_id_of(line), line_text(line)))
                last = None
            continue
        if index in attached:
            if cur is not None and repeats(line, cur):
                last = None  # The table's own heading, repeated.
                continue
            close()
            pending = [*pending, index] if pending and pending[-1] == index - 1 else [index]
            continue
        if name == "row":
            placed, stray = slots[index]
            label, label_ids, cells = data
            if not placed:
                held.append(Unplaced(number, line_id_of(line), line_text(line)))
                last = None
                continue
            if cur is not None and not {sets[gid] for gid in placed} & cur.comps:
                close()
                pending = []
            if cur is None:
                heads = [lines[item] for item in pending]
                serial[0] += 1
                cur = Builder(f"page-{number}-items-{serial[0]}", view.size, heading_runs(view, heads, None), [line_text(item) for item in heads], words_of(heads))
                made.append(cur)
                pending, mapping, offset = [], None, 0.0
            cur.comps |= {sets[gid] for gid in placed}
            keys = {}
            for gid, cell in placed.items():
                key = key_of(gid, mapping, number)
                keys[key] = cell
                cur.members.setdefault(key, []).append((cell.token, offset))
                cur.aligns.setdefault(key, groups[gid].align)
                cur.kinds.setdefault(key, "amount")
            if number not in cur.pages:
                cur.pages.append(number)
            code, code_ids, label = code_and_label(line, label, label_ids)
            rightmost = max(placed.values(), key=lambda cell: cell.token.box[2])
            mark, mark_ids = mark_of(view, line, rightmost)
            left = view.box[line.runs[0][0].id][0] - offset
            entry = {"page": number, "word_ids": [word.id for word in line.words], "label": label, "code": code, "code_word_ids": code_ids, "mark": mark,
                     "mark_word_ids": mark_ids, "keys": keys, "stray": stray, "joined": [], "indent": 0.0, "left": left}
            cur.entries.append(entry)
            cur.label_lefts.append(left)
            entry["indent"] = (left - median(cur.label_lefts)) / view.size
            last = (entry, index)
            continue
        # A line of text: a wrapped label or a side line of the row above, or nothing.
        entry = under_last(line) if cur is not None else None
        last = None
        if entry is None or not text_only(line):
            continue
        left = view.box[line.runs[0][0].id][0]
        label_left = median(cur.label_lefts) + offset
        if left < label_left - tolerance:
            continue
        kind = "wrap" if left - label_left <= tolerance else "side"
        entry["joined"].append(Joined(kind, line_id_of(line), [word.id for word in line.words], line_text(line)))
        last = (entry, index)
    if cur is not None:
        cur.frame = {key: {align: median(edge_of(token.box, align) - shift for token, shift in members) for align in ALIGNMENTS}
                     for key, members in cur.members.items()}
    return ([cur] if cur is not None else []), held


def join_line(view, line, name, data, entry, line_id):
    """The Joined line a count, weight, volume or reference line makes under its row, else None (a count or weight that doesn't make the row's amount is
    unplaced: FR-153)."""
    text, word_ids = line_text(line), [word.id for word in line.words]
    if name == "reference":
        return Joined("reference", line_id, word_ids, text)
    tokens = [cell.token for cell in entry["keys"].values()]

    def price_of(printed):
        word = next((word for word in line.words if printed in word.text), None)
        value = amount_of(printed)
        return Token("amount", [word.id], view.box[word.id], printed, value) if word is not None and value else None

    if name == "count":
        count, price = Decimal(data.group(1)), Decimal(data.group(2).replace(",", ""))
        if not makes(count * price, tokens):
            return None
        return Joined("count", line_id, word_ids, text, count=count, price=price_of(data.group(2)))
    weight, price = Decimal(data["weight"]), Decimal(data["price"].replace(",", ""))
    if name == "weight" and not makes(weight * price, tokens):
        return None
    return Joined(name, line_id, word_ids, text, weight=weight, unit=data["unit"], price=price_of(data["price"]))


def prepare(result):
    """`prepare_pages` of a saved reading's shared pages."""
    return prepare_pages(pages_of(result))


def prepare_pages(shared: list[SharedPage]):
    """The shared pages tokenized and each line classified, once: (page number, view, lines, line index -> [class, data]) for a page the engine reads,
    None for another. A part's reading (`read(result, keep, prepared_pages)`) takes these again instead of tokenizing its pages (FR-167: the engine reads the file once);
    `read` copies the classes before it settles them, so one preparation serves every part."""
    pages = []
    for page in shared:
        if page.coordinate_system is None:
            pages.append(None)
            continue
        view = PageView(page)
        lines = [prepared(view, line) for line in tokenize_page(view)]
        klass, above = {}, None
        for line in lines:
            klass[line.index] = list(classify(line, above))
            above = klass[line.index][0]
        pages.append((page.number, view, lines, klass))
    return pages


def read(result, keep=None, prepared_pages=None):
    """Read a saved reading (`PDFResult`) into its item tables: its pages as shared pages (`read_pages`)."""
    return read_pages(pages_of(result), keep, prepared_pages)


def read_pages(shared, keep=None, prepared_pages=None):
    """Read shared pages into their item tables. Only pages with positions are read. keep: a function of a saved layout line
    id, for the reading of one part of a file (FR-167): totals and the lines after them are settled on the lines it keeps alone (the rows and columns are still
    found on the whole page), and a page with none of its lines is read (the tables keep their ids) but closes nothing and continues no table into or out of the part.
    prepared_pages: `prepare(result)`, when the pages were prepared already."""
    pages, views, line_pages = [], {}, {}
    for page, found in zip(shared, prepare_pages(shared) if prepared_pages is None else prepared_pages):
        if found is None:
            pages.append(None)
            continue
        number, view, lines, klass = found
        views[number] = view
        owned = None if keep is None else {line.index for line in lines if any(keep(line_id) for line_id in view.lines([word.id for word in line.words]))}
        line_pages.update({line.id: number for line in page.layout_lines})
        pages.append(Page(number, view, lines, {index: list(entry) for index, entry in klass.items()}, owned=owned))
    settle([page for page in pages if page is not None])
    made, previous, anchors, unplaced_by_page, after_total, serial = [], [], [], {}, [], [0]
    segment = None
    for page in pages:
        if page is None:
            previous, segment = [], None
            continue
        if segment is not None and page.segment != segment:
            previous = []  # A new receipt starts here: the open tables are the earlier receipt's (D-SL1).
        segment = page.segment
        previous, held = read_page(page, previous, made, serial, anchors, after_total)
        unplaced_by_page[page.number] = held
    for order, anchor in enumerate(anchors):
        anchor.order = order
    tables = [finish(builder, views) for builder in made]
    unplaced, without = [], []
    for number, held in unplaced_by_page.items():
        if any(number in table.pages for table in tables):
            unplaced += held
        else:
            without.append(number)
    return ItemReading(tables, [], anchors, unplaced, after_total, without, line_pages)


__all__ = ["ANCHOR_WORDS", "COUNT_LINE", "MONEY_OFF_WORDS", "NOT_CODES", "PHONE", "REFERENCE_WORDS", "UNIT_WORDS", "Cell", "ItemAnchor", "ItemColumn", "ItemReading", "ItemRow",
           "ItemTable", "Joined", "Line", "Unplaced", "prepare", "read"]
