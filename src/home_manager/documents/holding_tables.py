"""Holding tables from a saved PDF reading's positioned words (specs/pdf-table-engine-investments, plan P1 - P3).

`read` takes one saved reading and returns a `HoldingReading`. It is pure and deterministic like `table_engine`, `pay_tables`, `charge_tables` and `item_tables`:
no store, model, network, clock or randomness, it never opens the PDF, and it imports nothing from `finance/` (nor from `extraction`). It imports the engine's
primitives and the pay engine's helpers, none of which is changed, and `ACCOUNT_GROUP` / `GAP` from `bill_split` to read an account key's value.

What it finds. A holding row starts at a visual line whose first run is text (the label) and that holds an amount token in a later run, with no date at its start
(FR-178). A percentage, a date, a ticker, a CUSIP, a rate and a maturity date are never money; a number followed by `shares`, `sh` or `units` is a quantity in a number column and label text inside the label; a
footnote mark joined to an amount (`1,423.94*`) is split from it and kept on the row (`marks`). Columns come from alignment alone, headings only label them
(FR-179). A line under a row with no amount, a wrapped name or a CUSIP line, joins the row; a text-only line directly above a group of rows is a section
title and the next `Total <title>` closes the section (FR-180). A line naming a summary amount is an anchor wherever it is printed (FR-181); the word lists
below are the fixed lists the spec names, kept in one place and documented in docs/documents.md. A run of dated lines is an `activity` other table, and when the
file prints two or more account key lines the pages before the first are a household preamble whose rows are one `household` other table (FR-185, FR-193). Every
other label-and-amount line is a row, a section total or another anchor, or an unplaced line (FR-185). A page with a layout and no candidate table is listed in
`pages_without_tables`; its lines are never unplaced.

Not here (SL-02, `finance/investment_tables.py`): which column is the quantity, the price or the value (FR-182), which candidate is the holdings table (FR-183), the
summary block's this-period column (FR-184), cash printed apart (FR-187), the guesses, the account split and the adapter. `HoldingReading.tables` holds every
candidate table, titled runs included (`kind` names a titled run's kind); the role pass moves the losers to `other_tables`.

Known limit: a phone number is not told from an amount unless it is `(555) 123-4567` shaped.
"""

from dataclasses import dataclass, field
import re
from statistics import median

from .bill_split import ACCOUNT_GROUP, GAP
from .pay_tables import (
    MAX_OFFSET,  # noqa: F401  (the page offset a continued table may sit at: `offset_of` applies it)
    column_sets,
    group_of,
    heading_runs,
    heads_above,
    is_heading_like,
    key_of,
    line_text,
    offset_of,
    readable,
    split_tails,
    text_only,
    words_of,
)
from .pdf_layout import visual_box
from .table_engine import (
    ALIGN,
    ALIGNMENTS,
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

# --- The fixed word lists (plan P1, P3; documented in docs/documents.md "Investment holdings from the printed columns") ---------------------------------------

# FR-181. Whole-label phrases: lower case, `&` as `and`, `$`, `:`, dot leaders and percent tokens removed (`clean_label`). `total` alone and `Total <words>` are
# decided by where they are printed, not here (`anchor_kind`).
ANCHOR_WORDS = {
    "ending_value": ("ending value", "ending account value", "total account value", "account value", "total value", "ending balance", "closing value",
                     "net account value", "total portfolio value"),
    "holdings_total": ("total holdings", "total securities", "total investments", "total portfolio", "total market value"),
    "cash": ("cash", "cash and cash equivalents", "cash and sweep", "sweep", "core position", "money market", "cash balance"),
    "accrued_interest": ("accrued interest",),
    "beginning_value": ("beginning value", "beginning balance", "beginning account value", "opening value", "starting value", "prior value"),
    "flow": ("deposits", "contributions", "withdrawals", "distributions", "transfers in", "transfers out", "dividends", "interest", "income", "fees", "charges"),
    "change_in_value": ("change in value", "change in market value", "market change", "investment gain/loss", "gain/loss"),
    "information": ("vested balance", "vested value", "total cost basis", "unrealized gain/loss", "estimated annual income", "yield", "loan balance"),
}
OUT_FLOWS = frozenset({"withdrawals", "distributions", "transfers out", "fees", "charges"})  # FR-184: the rest are money in.
PHRASE_KIND = {phrase: kind for kind, phrases in ANCHOR_WORDS.items() for phrase in phrases}
KEY_WORDS = ("account number", "account no.", "account no", "account #")  # FR-193 (G10): whole words anywhere on the line; a bare `Account` is none.
KEY_PATTERN = re.compile(r"\baccount\s*(?:number\b|no\b\.?|#)", re.IGNORECASE)
# Titles that give a run of rows the kind of a table that is not the holdings (FR-183, P3). The title matches whole, or at the end of a longer title.
OTHER_TABLE_TITLES = {
    "balance by source": "balance_by_source", "by source": "balance_by_source", "source": "balance_by_source",
    "asset allocation": "allocation", "allocation": "allocation", "by asset class": "allocation",
    "income summary": "income", "realized gain": "realized_gain", "realized gains": "realized_gain",
    "activity": "activity", "transactions": "activity",
}
# Heading words (P4): the role pass reads them; kept beside the other lists so every list is in one place.
QUANTITY_HEADS = ("quantity", "qty", "shares", "units", "par", "face")
PRICE_HEADS = ("price", "unit price", "share price", "nav")
VALUE_HEADS = ("market value", "value", "current value", "ending value", "balance", "total value", "amount")
COST_HEADS = ("cost basis", "cost", "total cost", "basis", "adjusted cost")
GAIN_HEADS = ("gain/loss", "gain", "loss", "unrealized gain/loss")
THIS_PERIOD_HEADS = ("this period", "current period", "this statement", "month", "quarter")
SHARE_UNITS = frozenset({"shares", "share", "sh", "sh.", "units", "unit"})  # A number followed by one is a quantity (in a number column) or label text (FR-178).
SYMBOL = re.compile(r"[A-Z]{1,6}|[A-Z0-9]{9}")  # A ticker or a CUSIP.
FOOTNOTE = re.compile(r"^(?P<amount>[-(]?\$?\d[\d,]*(?:\.\d+)?\)?)(?P<mark>\*+|†|‡|[a-e])$")
BLOCK_KINDS = frozenset({"beginning_value", "flow", "change_in_value", "ending_value"})  # FR-184: consecutive anchors of these kinds form the summary block.
UNDER = 2.5  # A line is directly under a row when its baseline is at most this many font sizes below the row's.


# --- Contracts (plan P2) ---------------------------------------------------------------------------------------------------------------------------

@dataclass
class HoldingColumn:
    id: str
    align: str  # right, left or centre
    edge: float  # The group's median edge, in the table's first page.
    extent: tuple[float, float]
    zone: tuple[float, float]
    labels: list[str] = field(default_factory=list)  # Heading words over it, top to bottom.
    label_words: list[list[str]] = field(default_factory=list)  # The word ids of each label.
    kind: str = "amount"  # amount, integer (every value printed in it is a whole number) or text (the symbol column)


@dataclass
class Joined:
    line_id: str
    word_ids: list[str]
    text: str


@dataclass
class HoldingRow:
    page: int
    table_id: str
    row: int  # 1-based among the table's rows in printed order (the adapter's `<table>-row-<r>`).
    line_ids: list[str]  # Its own line, then every joined line in order.
    word_ids: list[str]  # Its own line's words.
    label: str  # The label column's text: the symbol column's cell is not in it.
    label_word_ids: list[str]
    symbol: str | None
    symbol_word_ids: list[str]
    cells: dict[str, Token]  # Column id to the token printed there (the symbol column's cell too).
    joined: list[Joined] = field(default_factory=list)
    section: str | None = None  # The title of the section the row is in.
    stray: list[Token] = field(default_factory=list)  # Amounts of the line that sit in no column of the table.
    marks: list[str] = field(default_factory=list)  # Footnote marks joined to the row's amounts.
    cash_word: bool = False  # A cash-word line inside the table (`Cash & Sweep`): a row, never a cash anchor.


@dataclass
class Anchor:
    page: int
    line_id: str
    word_ids: list[str]
    kind: str  # ending_value, holdings_total, cash, accrued_interest, beginning_value, flow, change_in_value, information, section_total or other_total
    tokens: dict  # Column id (None: in no column of a table or block) to the amount printed there.
    order: int  # Reading order over the whole reading: 0, 1, 2 ...
    label: str = ""  # The line's label as `clean_label` reads it.
    direction: str | None = None  # A flow's: in or out, from its word (FR-184).


@dataclass
class Section:
    table_id: str
    title_line_id: str
    title: str
    total: Anchor | None
    row_ids: list[str]


@dataclass
class HoldingTable:
    id: str  # page-<p>-holdings-<n>
    pages: list[int]
    label_column: tuple[float, float]
    symbol_column: str | None
    columns: list[HoldingColumn]
    rows: list[HoldingRow]
    headings: list[str]  # The text of the heading lines, top to bottom.
    sections: list[Section] = field(default_factory=list)
    total: Anchor | None = None  # The anchor that closed the table.
    title: str | None = None  # A titled run's title (`Balance by Source`).
    kind: str | None = None  # A titled run's kind (`balance_by_source`, `allocation`, ...), else None.


@dataclass
class OtherTable:
    id: str
    kind: str  # activity or household here; the role pass adds balance_by_source, allocation, income, realized_gain and other
    pages: list[int]
    line_ids: list[str]
    rows: list[HoldingRow]
    columns: list[HoldingColumn] = field(default_factory=list)
    title: str | None = None
    total: Anchor | None = None


@dataclass
class SummaryBlock:
    line_ids: list[str]
    anchors: list[Anchor]
    columns: list[str]  # Column ids, left to right.
    heads: dict[str, list[str]]  # Column id to the heading words over it.


@dataclass
class KeyLine:
    page: int
    line_id: str
    last_four: str


@dataclass
class Unplaced:
    page: int
    line_id: str
    text: str


@dataclass
class HoldingReading:
    tables: list[HoldingTable]
    other_tables: list[OtherTable] = field(default_factory=list)
    anchors: list[Anchor] = field(default_factory=list)
    blocks: list[SummaryBlock] = field(default_factory=list)
    keys: list[KeyLine] = field(default_factory=list)
    unplaced: list[Unplaced] = field(default_factory=list)
    pages_without_tables: list[int] = field(default_factory=list)
    line_pages: dict[str, int] = field(default_factory=dict)  # Every saved line id of a page that was read, to its page.
    preamble_pages: list[int] = field(default_factory=list)


@dataclass
class HCell:
    kind: str  # amount or integer
    token: Token


@dataclass
class Cut:
    """A line cut into its label and cells: `runs` are the label's runs (the first, then any run before the first cell run), `cells` the amounts after."""
    label: str
    word_ids: list[str]
    runs: list[list]
    cells: list[HCell]


# --- Words -------------------------------------------------------------------------------------------------------------------------------------

def clean_label(text):
    """A label for the anchor list (FR-181): lower case; `&` as `and`; `$`, `:`, dot leaders and percent tokens removed; whitespace collapsed."""
    text = text.lower().replace("&", " and ")
    text = re.sub(r"\S*%\S*", " ", text)
    text = re.sub(r"\.{2,}|…+|[$:]", " ", text)
    return " ".join(text.split())


def anchor_kind(label):
    """(kind, direction, rest) of a summary anchor whose label (before its amount) is this text, else None (FR-181). The label matches one phrase of `ANCHOR_WORDS`
    whole, or two or more of one kind joined by `and`, `,` or `/`, longest phrase first. `total` alone is kind `total` and a `Total <words>` line that is no
    phrase is kind `total_named` with the words as `rest`: where they are printed decides what they are (`read_page`)."""
    text = clean_label(label)
    if not text:
        return None
    if text in PHRASE_KIND:
        kind = PHRASE_KIND[text]
        return kind, ("out" if text in OUT_FLOWS else "in") if kind == "flow" else None, None
    parts = [part.strip() for part in re.split(r"\s+and\s+|\s*,\s*|\s*/\s*", text) if part.strip()]
    if len(parts) >= 2 and all(part in PHRASE_KIND for part in parts) and len({PHRASE_KIND[part] for part in parts}) == 1:
        kind = PHRASE_KIND[parts[0]]
        return kind, ("out" if parts[0] in OUT_FLOWS else "in") if kind == "flow" else None, None
    if text == "total":
        return "total", None, ""
    if text.startswith("total "):
        return "total_named", None, text[6:]
    return None


def table_title_kind(text):
    """The kind a text-only title gives the run of rows under it (`balance_by_source`, ...), else None: the title is a phrase of `OTHER_TABLE_TITLES` whole or at its end."""
    cleaned = clean_label(text)
    for phrase in sorted(OTHER_TABLE_TITLES, key=len, reverse=True):
        if cleaned == phrase or cleaned.endswith(" " + phrase):
            return OTHER_TABLE_TITLES[phrase]
    return None


def key_of_line(text):
    """The last four digits of the account a line prints after a key word (FR-193), else None: the value is read as a bill's account is (digits, hyphens and masking
    characters, at least four digits); `Account XXXX-1111` with no key word is none (G10)."""
    found = KEY_PATTERN.search(text)
    if not found:
        return None
    rest = GAP.sub("", text[found.end():])
    value = []
    for word in rest.split():
        if not ACCOUNT_GROUP.match(word):
            break
        value.append(word)
    digits = re.sub(r"\D", "", "".join(value))
    return digits[-4:] if len(digits) >= 4 else None


# --- Lines -------------------------------------------------------------------------------------------------------------------------------------

def rebuilt(line, tokens):
    return Line(line.index, line.words, line.runs, tokens, [found[0].kind in ("text", "integer") for found in tokens])


def split_marks(view, line, letters):
    """A footnote mark joined to an amount (`1,423.94*`, one word) becomes the amount and the mark, two tokens over the word's two parts, so the amount's box ends at
    its own last digit (FR-178). A letter `a` - `e` is a mark only when `letters` lists its word (the column's other values carry none)."""
    characters = view.layout.characters
    matrix = view.layout.page_to_preview
    by_id = {word.id: word for word in view.layout.words}
    changed, runs = False, []
    for found in line.tokens:
        made = []
        for token in found:
            match = FOOTNOTE.match(token.text) if token.kind == "text" and len(token.word_ids) == 1 else None
            word = by_id.get(token.word_ids[0]) if match else None
            if (match is None or word is None or amount_of(match["amount"]) in (None, (None, None, None)) or len(word.character_indexes) != len(token.text)
                    or match["mark"] in "abcde" and token.word_ids[0] not in letters):
                made.append(token)
                continue
            cut = len(match["amount"])
            amount_box = union(visual_box(matrix, characters[index].bbox) for index in word.character_indexes[:cut])
            mark_box = union(visual_box(matrix, characters[index].bbox) for index in word.character_indexes[cut:])
            made += [Token("amount", token.word_ids, amount_box, match["amount"], amount_of(match["amount"])), Token("text", token.word_ids, mark_box, match["mark"])]
            changed = True
        runs.append(made)
    return rebuilt(line, runs) if changed else line


def merge_units(view, line):
    """A number directly followed in its run by `shares`, `sh` or `units` is a quantity (FR-178). Inside the label's words it is label text, never money: one text token over both.
    Starting its run, printed apart from the words before it (more than 0.6 of a font size) or followed only by numbers, it sits in a number column: one number token over
    both words that quotes the number (the unit is the word that says it is a quantity, CR1-2)."""
    changed, runs = False, []
    for found in line.tokens:
        merged, index = [], 0
        while index < len(found):
            token, after = found[index], found[index + 1] if index + 1 < len(found) else None
            if token.kind in ("amount", "integer") and after is not None and after.kind == "text" and after.text.lower() in SHARE_UNITS:
                box = union((token.box, after.box))
                before = found[index - 1] if index else None
                cell = all(numeric(other) for other in found[index + 2:]) and (before is None or found[index + 2:] or token.box[0] - before.box[2] > view.size * 0.6)
                merged.append(Token(token.kind, [*token.word_ids, *after.word_ids], box, token.text, token.value) if cell
                              else Token("text", [*token.word_ids, *after.word_ids], box, f"{token.text} {after.text}"))
                index += 2
                changed = True
            else:
                merged.append(token)
                index += 1
        runs.append(merged)
    return rebuilt(line, runs) if changed else line


def without_phones(line):
    """`(555) 123-4567` is text: the tokenizer reads `(555)` as an amount."""
    changed, runs = False, []
    for found in line.tokens:
        made = []
        for position, token in enumerate(found):
            after = found[position + 1] if position + 1 < len(found) else None
            if token.kind == "amount" and re.fullmatch(r"\(\d{3}\)", token.text) and after is not None and re.fullmatch(r"\d{3}-\d{4}", after.text):
                made.append(Token("text", token.word_ids, token.box, token.text))
                changed = True
            else:
                made.append(token)
        runs.append(made)
    return rebuilt(line, runs) if changed else line


def numeric(token):
    return token.kind == "integer" or readable(token)


def split_apart(view, line):
    """A run led by text whose last tokens are numbers printed apart from the words before them (more than 0.6 of a font size past, where a space is 0.28) is two runs:
    a quantity printed within a label gap of its symbol (`SYBX 152.347`) is a cell, not label text (FR-178)."""
    changed, runs, tokens_by_run = False, [], []
    for run, found in zip(line.runs, line.tokens):
        cut = None
        if found and found[0].kind == "text":
            for index in range(1, len(found)):
                if all(numeric(token) for token in found[index:]) and found[index].box[0] - found[index - 1].box[2] > view.size * 0.6:
                    cut = index
                    break
        position = next((number for number, word in enumerate(run) if word.id == found[cut].word_ids[0]), None) if cut is not None else None
        if position:
            runs += [run[:position], run[position:]]
            tokens_by_run += [found[:cut], found[cut:]]
            changed = True
        else:
            runs.append(run)
            tokens_by_run.append(found)
    if not changed:
        return line
    return Line(line.index, line.words, runs, tokens_by_run, [found[0].kind in ("text", "integer") for found in tokens_by_run])


def prepared(view, line, letters):
    return split_tails(split_apart(view, without_phones(merge_units(view, split_marks(view, line, letters)))))


def lettered_marks(view, lines):
    """The word ids of amounts printed with a trailing letter `a` - `e` that are footnote marks: the letter's amount lines up (right edge) with plain amounts, and no
    other amount in its column carries a letter (FR-178)."""
    plain, lettered = [], []
    for line in lines:
        for found in line.tokens:
            for token in found:
                if token.kind == "amount" and token.value[0] is not None:
                    plain.append(token.box[2])
                elif token.kind == "text" and len(token.word_ids) == 1:
                    match = FOOTNOTE.match(token.text)
                    if match and match["mark"] in "abcde" and amount_of(match["amount"]) not in (None, (None, None, None)):
                        lettered.append((token.word_ids[0], token.box[2] - view.size * 0.5 * len(match["mark"])))
    tolerance = view.size * ALIGN
    found = set()
    for word_id, edge in lettered:
        near = [other for other, other_edge in lettered if other != word_id and abs(other_edge - edge) <= tolerance]
        if not near and any(abs(box - edge) <= tolerance for box in plain):
            found.add(word_id)
    return found


def cells_of(tokens, led):
    """The cells one run after the label holds. A run led by text or a number holds at most a lone whole number, or numbers only (two columns printed closer than a
    label gap: `40 250.00`); any other run holds its amounts and its lone whole number."""
    if led:
        if len(tokens) == 1 and tokens[0].kind == "integer":
            return [HCell("integer", tokens[0])]
        if tokens and tokens[0].kind == "integer" and all(token.kind == "integer" or readable(token) for token in tokens):
            return [HCell("integer" if token.kind == "integer" else "amount", token) for token in tokens]
        return []
    return [HCell("amount", token) for token in tokens if readable(token)] + ([HCell("integer", tokens[0])] if len(tokens) == 1 and tokens[0].kind == "integer" else [])


def shape(line, dated=False):
    """The line's `Cut` when it has the shape of a row: its first run holds the label (text first, or a date first when `dated`, and a word of text in it), the runs up
    to the first run with a cell are label too, and at least one cell follows. Else None."""
    if not line.runs or not line.tokens[0]:
        return None
    first = line.tokens[0][0]
    if not (first.kind in ("text", "integer") or dated and first.kind == "date") or not any(token.kind == "text" for token in line.tokens[0]):
        return None
    cells, label_runs, seen = [], [line.runs[0]], False
    for run, tokens, led in zip(line.runs[1:], line.tokens[1:], line.led_by_text[1:]):
        found = cells_of(tokens, led)
        if found:
            seen = True
            cells.extend(found)
        elif not seen:
            label_runs.append(run)
    if not cells:
        return None
    words = [word for run in label_runs for word in run]
    return Cut(" ".join(word.text for word in words), [word.id for word in words], label_runs, cells)


def classify(line):
    """(class, data) of a line, first match wins (P3): activity (a Cut), anchor ((kind, direction, rest, label, tokens)), row (a Cut) or text."""
    if not line.runs or not line.tokens or not line.tokens[0]:
        return "text", None
    if line.tokens[0][0].kind == "date":
        cut = shape(line, dated=True)
        return ("activity", cut) if cut else ("text", None)
    cut = shape(line)
    found = None
    if cut:
        found = anchor_kind(cut.label)
        tokens = [cell.token for cell in cut.cells]
        label = cut.label
    else:
        amounts = [token for token in line.all_tokens() if readable(token)]
        if amounts:
            before = []
            for word in line.words:
                if word.id == amounts[0].word_ids[0]:
                    break
                before.append(word.text)
            label = " ".join(before)
            found = anchor_kind(label)
            tokens = amounts
    if found:
        return "anchor", (found[0], found[1], found[2], clean_label(label), tokens)
    return ("row", cut) if cut else ("text", None)


# --- Pages ---------------------------------------------------------------------------------------------------------------------------------------

def prepare(result):
    """The pages of a saved reading tokenized, once: (page number, view, lines) for a page the engine reads, None for another. A part's reading (`read(result, keep,
    prepared_pages)`) takes these again instead of tokenizing its pages (the engine reads the file once)."""
    pages = []
    for page in result.pages:
        if page.method != "embedded_text" or page.layout is None:
            pages.append(None)
            continue
        view = PageView(page.layout)
        raw = tokenize_page(view)
        letters = lettered_marks(view, raw)
        pages.append((page.number, view, [prepared(view, line, letters) for line in raw]))
    return pages


@dataclass
class Builder:
    """A table being read: it may take rows from later pages."""
    id: str
    kind: str  # holdings, titled, activity or household
    size: float
    head_runs: list  # (text, box, word ids) of the heading lines' runs, top to bottom.
    headings: list[str]
    heading_words: set
    title: str | None = None
    title_line_id: str | None = None
    title_kind: str | None = None
    entries: list = field(default_factory=list)
    members: dict = field(default_factory=dict)  # column key -> [(token, page offset)]
    aligns: dict = field(default_factory=dict)
    comps: set = field(default_factory=set)  # The column sets of the page being read that its rows use.
    label_lefts: list = field(default_factory=list)
    pages: list = field(default_factory=list)
    frame: dict = field(default_factory=dict)  # column key -> {alignment: edge} in the first page's frame, while the table is open.
    sections: list = field(default_factory=list)  # dicts: title, title_line_id, total (Anchor|None), entries (indexes)
    open_section: dict | None = None
    total: Anchor | None = None
    mapping: dict | None = None  # The page offset's group id to column key map while a continued table is read
    offset: float = 0.0


def extent_of(builder, key):
    boxes = [(token.box[0] - offset, token.box[2] - offset) for token, offset in builder.members[key]]
    return min(box[0] for box in boxes), max(box[1] for box in boxes)


def finish_columns(builder, ids, prefix):
    """The builder's columns left to right with zones and heading labels, in the first page's frame."""
    keys = sorted(builder.members, key=lambda key: sum(extent_of(builder, key)) / 2)
    extents = [extent_of(builder, key) for key in keys]
    centres = [sum(extent) / 2 for extent in extents]
    gaps = [right - left for left, right in zip(centres, centres[1:])]
    zones = zones_between(extents, median(gaps) / 2 if gaps else builder.size * LONE_REACH) if keys else []
    columns = []
    for key, extent, zone in zip(keys, extents, zones):
        align = builder.aligns[key]
        edge = median(edge_of(token.box, align) - offset for token, offset in builder.members[key])
        named = [(text, words) for text, box, words in builder.head_runs if in_zone(box, zone)]
        kind = "text" if key == "symbol" else "integer" if all(token.kind == "integer" for token, _ in builder.members[key]) else "amount"
        columns.append(HoldingColumn(f"{prefix}-column-{len(columns) + 1}", align, edge, extent, zone, [text for text, _ in named], [words for _, words in named], kind))
        ids[key] = columns[-1].id
    return columns


def symbol_decision(builder, tolerance):
    """Whether the table has a symbol column (P3): some row prints one text cell between its label and its first amount, every such cell is a ticker or a CUSIP, and
    they line up on their left edges."""
    cands = [entry for entry in builder.entries if entry["extras"]]
    if not cands or not all(len(entry["extras"]) == 1 and SYMBOL.fullmatch(entry["extras"][0][0]) for entry in cands):
        return False
    lefts = [entry["extras"][0][2][0] - entry["shift"] for entry in cands]
    return max(lefts) - min(lefts) <= tolerance


def finish(builder, view_of, ids_of, serial_kind):
    """A builder's HoldingTable or OtherTable (plan P2)."""
    tolerance = builder.size * ALIGN
    symbol = builder.kind in ("holdings", "titled") and symbol_decision(builder, tolerance)
    if symbol:
        for entry in builder.entries:
            if entry["extras"]:
                text, word_ids, box = entry["extras"][0]
                token = Token("text", word_ids, box, text)
                builder.members.setdefault("symbol", []).append((token, entry["shift"]))
                builder.aligns.setdefault("symbol", "left")
                entry["keys"]["symbol"] = token
    ids = {}
    columns = finish_columns(builder, ids, builder.id)
    ids_of[builder.id] = ids
    rows, row_ids = [], {}
    for number, entry in enumerate(builder.entries, 1):
        view = view_of[entry["page"]]
        own = view.lines(entry["word_ids"])
        joined = entry["joined"]
        line_ids = list(dict.fromkeys([*own, *(item.line_id for item in joined)]))
        cells = {ids[key]: token for key, token in entry["keys"].items() if key in ids}
        if symbol and entry["extras"]:
            label_ids, label_text, symbol_text, symbol_ids = entry["label_ids"], entry["label"], entry["extras"][0][0], entry["extras"][0][1]
        else:
            label_ids = [*entry["label_ids"], *[word for _, words, _ in entry["extras"] for word in words]]
            label_text = " ".join([entry["label"], *[text for text, _, _ in entry["extras"]]])
            symbol_text, symbol_ids = None, []
        section = builder.sections[entry["section"]]["title"] if entry["section"] is not None else None
        rows.append(HoldingRow(entry["page"], builder.id, number, line_ids, entry["word_ids"], label_text, label_ids, symbol_text, symbol_ids, cells, joined, section,
                               entry["stray"], entry["marks"], entry["cash_word"]))
        row_ids[len(row_ids)] = f"{builder.id}-row-{number}"
    lefts = builder.label_lefts
    label_column = (min(lefts) if lefts else (columns[0].zone[0] if columns else 0.0), columns[0].zone[0] if columns else 0.0)
    if builder.kind in ("holdings", "titled"):
        sections = [Section(builder.id, item["title_line_id"], item["title"], item["total"], [row_ids[index] for index in item["entries"]]) for item in builder.sections]
        return HoldingTable(builder.id, builder.pages, label_column, ids.get("symbol"), columns, rows, builder.headings, sections, builder.total,
                            builder.title if builder.kind == "titled" else None, builder.title_kind if builder.kind == "titled" else None)
    return OtherTable(builder.id, builder.kind, builder.pages, [line for row in rows for line in row.line_ids], rows, columns, builder.title, builder.total)


def inside(cell, groups):
    """The one column group the cell printed mostly inside (its edge did not line up with the group's), else None."""
    token = cell.token
    width = max(token.box[2] - token.box[0], 1e-9)
    found = [gid for gid, group in groups.items() if (min(token.box[2], group.extent[1]) - max(token.box[0], group.extent[0])) / width >= 0.5]
    return found[0] if len(found) == 1 else None


@dataclass
class BlockInfo:
    """A summary block found on a page: its anchors with their tokens' column groups, and the heading lines above it."""
    number: int
    view: PageView
    anchors: list  # (Anchor, [(group id, token)])
    heads: list
    ids: dict = field(default_factory=dict)  # group id -> column id, set when the block is finished


class Out:
    """What the pages add up to: anchors, builders, blocks, the anchors' column fix-ups and each page's unplaced lines."""

    def __init__(self):
        self.anchors, self.builders, self.blocks, self.fixups, self.unplaced_by_page, self.counters, self.house = [], [], [], [], {}, {}, None

    def serial(self, kind, number):
        self.counters[kind] = self.counters.get(kind, 0) + 1
        return f"page-{number}-{kind}-{self.counters[kind]}"


def read_page(number, view, lines, klass, previous, out, preamble):
    """One page: its anchors, rows, joined lines, sections, tables, summary blocks and unplaced lines (P3). `previous` are the tables still open from the page
    before; returns the tables still open at this page's end."""
    tolerance = view.size * ALIGN
    by_index = {line.index: line for line in lines}
    consumed = {index for index, (name, _) in klass.items() if name in ("anchor", "activity", "skip")}
    rows = [line for line in lines if klass[line.index][0] == "row"]
    attached = set() if preamble else {index for line in rows for index in heads_above(lines, consumed, line.index)}
    cells = {}
    for line in lines:
        name, data = klass[line.index]
        if name in ("row", "activity"):
            cells[line.index] = data.cells
        elif name == "anchor":
            cells[line.index] = [HCell("amount", token) for token in data[4]]

    def line_id_of(line):
        return (view.lines([line.words[0].id]) or [""])[0]

    def supported(members, alignment, centre):
        first = min(members)
        # A heading label supports the column: a run, or one phrase of a run printed close to its neighbours (`Price Market Value`: its last word is the label's edge).
        return 1 if any(index < first and any(abs(edge_of(union(view.box[word.id] for word in piece), alignment) - centre) <= tolerance
                                              for run in lines[index].runs for piece in (run, *(run[:end] for end in range(1, len(run))), *(run[start:] for start in range(1, len(run)))))
                        for index in attached) else 0

    flat = [(index, cell) for index in sorted(cells) for cell in cells[index]]
    entries = [(cell.token, index) for index, cell in flat]
    groups, group_of_cell = {}, {}
    for alignment, local in choose_alignments(entries, tolerance, supported):
        gid = len(groups)
        groups[gid] = group_of(entries, local, alignment)
        group_of_cell.update({id(flat[item][1]): gid for item in local})
    slots = {}
    for index, found in cells.items():
        placed, stray = {}, []
        for cell in found:
            gid = group_of_cell.get(id(cell))
            if gid is None:
                gid = inside(cell, groups)
            if gid is None or gid in placed:
                stray.append(cell)
            else:
                placed[gid] = cell
        slots[index] = (placed, stray)
    sets = column_sets({index: slots[index] for index, (name, _) in klass.items() if name in ("row", "activity")})

    cur, last, act, titles, pending, held = None, None, None, [], [], []  # last: (entry, line index) of the row a joined line may belong to
    section_total_at, touched, page_anchors = -1, [], []
    first = next((line.index for line in rows if slots[line.index][0]), None)
    if first is not None and not preamble:
        for builder in reversed(previous):
            matched = offset_of(builder, groups, list(slots[first][0]), view.size)
            if matched:
                cur = builder
                cur.offset, cur.mapping = matched
                touched.append(cur)
                break
    if cur is not None:
        # A table continued from the page before keeps its columns (FR-179): a cell that sits where one of them was, though too few rows here make its own, is in it.
        for line in rows:
            placed, stray = slots[line.index]
            for cell in list(stray):
                used = {cur.mapping.get(gid) for gid in placed}
                near = [(abs(edge_of(cell.token.box, cur.aligns[key]) - (edges[cur.aligns[key]] + cur.offset)), key) for key, edges in cur.frame.items()
                        if key not in used and abs(edge_of(cell.token.box, cur.aligns[key]) - (edges[cur.aligns[key]] + cur.offset)) <= tolerance]
                if near:
                    gid = len(groups)
                    groups[gid] = group_of([(cell.token, 0)], [0], cur.aligns[min(near)[1]])
                    cur.mapping[gid] = min(near)[1]
                    group_of_cell[id(cell)] = gid
                    placed[gid] = cell
                    stray.remove(cell)
        sets = column_sets({index: slots[index] for index, (name, _) in klass.items() if name in ("row", "activity")})
        cur.comps = {sets[gid] for gid in cur.mapping if gid in sets}

    def close():
        nonlocal cur, last
        cur, last = None, None

    def new_builder(kind, title=None, title_line_id=None, title_kind=None):
        heads = [lines[item] for item in pending] if kind in ("holdings", "titled") else []
        builder = Builder(out.serial("holdings" if kind in ("holdings", "titled") else kind, number), kind, view.size, heading_runs(view, heads, None),
                          [line_text(item) for item in heads], words_of(heads), title, title_line_id, title_kind)
        out.builders.append(builder)
        touched.append(builder)
        return builder

    def column_key(builder, gid):
        return key_of(gid, builder.mapping, number)

    def in_table(builder, placed):
        return builder is not None and any(column_key(builder, gid) in builder.members for gid in placed)

    def title_of(index):
        return next((item for item in titles if item[2] == index - 1), None)

    def repeats(line):
        """Whether a heading line only repeats the open table's own: its words are the table's, and the row after it prints in the table's columns."""
        if not words_of([line]) <= cur.heading_words:
            return False
        after = next((item.index for item in rows if item.index > line.index), None)
        return after is None or not slots[after][0] or bool({sets[gid] for gid in slots[after][0]} & cur.comps)

    def add_entry(builder, line, cut, placed, stray, cash_word=False):
        keys, marks = {}, []
        stray = [cell.token for cell in stray]
        for gid, cell in placed.items():
            key = column_key(builder, gid)
            keys[key] = cell.token
            builder.members.setdefault(key, []).append((cell.token, builder.offset))
            builder.aligns.setdefault(key, groups[gid].align)
        flat = line.all_tokens()
        for before, token in zip(flat, flat[1:]):
            if token.kind == "text" and token.word_ids == before.word_ids and before.kind == "amount":
                marks.append(token.text)
        if number not in builder.pages:
            builder.pages.append(number)
        extras = [(" ".join(word.text for word in run), [word.id for word in run], union(view.box[word.id] for word in run)) for run in cut.runs[1:]]
        left = view.box[line.runs[0][0].id][0] - builder.offset
        entry = {"page": number, "word_ids": [word.id for word in line.words], "label": " ".join(word.text for word in cut.runs[0]),
                 "label_ids": [word.id for word in cut.runs[0]], "extras": extras, "keys": keys, "stray": stray, "joined": [], "marks": marks, "cash_word": cash_word,
                 "section": None, "shift": builder.offset, "left": left}
        if builder.open_section is not None:
            entry["section"] = builder.sections.index(builder.open_section)
            builder.open_section["entries"].append(len(builder.entries))
        builder.entries.append(entry)
        builder.label_lefts.append(left)
        return entry

    def make_anchor(line, kind, direction, label, tokens, owner):
        anchor = Anchor(number, line_id_of(line), [word.id for word in line.words], kind, {}, 0, label, direction)
        out.anchors.append(anchor)
        page_anchors.append((anchor, line.index, tokens, owner))
        return anchor

    def under_last(line):
        if last is None or line.index != last[1] + 1:
            return None
        return last[0] if view.row_baseline[line.index] - view.row_baseline[last[1]] <= view.size * UNDER else None

    def row_below(line):
        """The row (or a dated activity line, or a cash-word line inside the open table) on the very next line, within `UNDER`, else None."""
        after = by_index.get(line.index + 1)
        if after is None or view.row_baseline[after.index] - view.row_baseline[line.index] > view.size * UNDER:
            return None
        name, data = klass[after.index]
        if name in ("row", "activity") and slots[after.index][0]:
            return after
        if name == "anchor" and data[0] == "cash" and cur is not None and cur.kind == "holdings" and in_table(cur, slots[after.index][0]):
            return after
        return None

    for line in lines:
        index = line.index
        name, data = klass[index]
        if name == "skip":
            last, act = None, None
            continue
        if name == "activity":
            placed, stray = slots[index]
            if act is None or act["line"] != index - 1:
                title = title_of(index)
                builder = new_builder("activity", title[0] if title else None, title[1] if title else None)
                act = {"builder": builder, "line": index}
            builder = act["builder"]
            builder.offset, builder.mapping = 0.0, None
            add_entry(builder, line, data, placed, stray)
            act["line"] = index
            last = None
            continue
        if name == "anchor":
            kind, direction, rest, label, tokens = data
            placed, stray = slots[index]
            under_table = cur is not None and (last is not None and last[1] == index - 1 or section_total_at == index - 1)
            resolved = kind
            if kind == "total":
                resolved = "other_total" if preamble or not under_table else "holdings_total" if cur.kind == "holdings" else "other_total"
            elif kind == "total_named":
                section = cur.open_section if cur is not None and not preamble else None
                resolved = "section_total" if section is not None and clean_label(section["title"]) == rest else "other_total"
            elif kind == "cash" and not preamble and cur is not None and cur.kind == "holdings" and in_table(cur, placed):
                cut = shape(line)
                if cut is not None:
                    last = (add_entry(cur, line, cut, placed, stray, cash_word=True), index)
                    continue
            anchor = make_anchor(line, resolved, direction, label, tokens, cur)
            if resolved == "section_total":
                cur.open_section["total"] = anchor
                cur.open_section = None
                section_total_at = index
                last = None
                continue
            if cur is not None and (resolved == "holdings_total" and (kind == "total" or in_table(cur, placed)) or resolved == "ending_value" and in_table(cur, placed)
                                    or resolved == "other_total" and cur.kind == "titled" and under_table):
                cur.total = anchor
                close()
            last = None
            continue
        if index in attached:
            if cur is not None and repeats(line):
                last = None  # The table's own heading, repeated.
                continue
            close()
            pending = [*pending, index] if pending and pending[-1] == index - 1 else [index]
            continue
        if name == "row":
            placed, stray = slots[index]
            if not placed:
                held.append(Unplaced(number, line_id_of(line), line_text(line)))
                last = None
                continue
            if preamble:
                if out.house is None:
                    title = title_of(index)
                    out.house = new_builder("household", title[0] if title else None, title[1] if title else None)
                elif out.house not in touched:
                    touched.append(out.house)
                out.house.offset, out.house.mapping = 0.0, None
                last = (add_entry(out.house, line, data, placed, stray), index)
                continue
            if cur is not None and not {sets[gid] for gid in placed} & cur.comps:
                close()
                pending = []
            if cur is None:
                title = title_of(index)
                if title is not None and title[3] is not None:
                    cur = new_builder("titled", title[0], title[1], title[3])
                else:
                    cur = new_builder("holdings")
                    if title is not None:
                        cur.open_section = {"title": title[0], "title_line_id": title[1], "total": None, "entries": []}
                        cur.sections.append(cur.open_section)
                pending, cur.mapping, cur.offset = [], None, 0.0
            cur.comps |= {sets[gid] for gid in placed}
            last = (add_entry(cur, line, data, placed, stray), index)
            continue
        # A line of text: a wrapped label or a side line of the row above, a title of the rows below, or nothing.
        entry = under_last(line) if cur is not None else None
        below = row_below(line)
        title = False
        if text_only(line) and not is_heading_like(line) and len(line.runs) == 1 and below is not None:
            title = entry is None or view.row_baseline[below.index] - view.row_baseline[index] < view.row_baseline[index] - view.row_baseline[last[1]] - 0.5
        last = None
        if title:
            kind = table_title_kind(line_text(line))
            titles.append((line_text(line), line_id_of(line), index, kind))
            if kind is not None:
                close()
                pending = []
            elif cur is not None and not preamble:
                cur.open_section = {"title": line_text(line), "title_line_id": line_id_of(line), "total": None, "entries": []}
                cur.sections.append(cur.open_section)
            continue
        if entry is None or not text_only(line):
            continue
        if view.box[line.runs[0][0].id][0] < median(cur.label_lefts) + cur.offset - tolerance:
            continue
        entry["joined"].append(Joined(line_id_of(line), [word.id for word in line.words], line_text(line)))
        last = (entry, index)
    if cur is not None:
        cur.frame = {key: {align: median(edge_of(token.box, align) - shift for token, shift in members) for align in ALIGNMENTS}
                     for key, members in cur.members.items() if key != "symbol"}
    out.unplaced_by_page[number] = held
    # The summary blocks (FR-184): consecutive anchors of the block kinds. Their tokens' columns are the block's own.
    runs, run = [], []
    for item in page_anchors:
        if item[0].kind in BLOCK_KINDS and (not run or item[1] == run[-1][1] + 1):
            run.append(item)
            continue
        runs.append(run)
        run = [item] if item[0].kind in BLOCK_KINDS else []
    runs.append(run)
    owner_of = {}
    for found in runs:
        if len(found) < 2:
            continue
        heads = [lines[item] for item in heads_above(lines, consumed, found[0][1])]
        block = BlockInfo(number, view, [], heads)
        block_entries = [(token, index) for _, index, tokens, _ in found for token in tokens]
        local = {}  # The block's columns come from its own amounts alone: a table's column printed close to one does not split or join them.
        for gid, (_, positions) in enumerate(choose_alignments(block_entries, tolerance, lambda members, alignment, centre: 0)):
            local.update({id(block_entries[position][0]): gid for position in positions})
        for anchor, _index, tokens, _ in found:
            block.anchors.append((anchor, [(local.get(id(token)), token) for token in tokens]))
            owner_of[id(anchor)] = block
        out.blocks.append(block)
    for anchor, index, tokens, owner in page_anchors:
        ids = {id(cell.token): group_of_cell.get(id(cell)) for cell in cells[index]}
        if id(anchor) in owner_of:
            continue
        found = []
        for token in tokens:
            gid = ids.get(id(token))
            home = None
            if gid is not None:
                for builder in ([owner] if owner is not None else []) + list(reversed(touched)):
                    if column_key(builder, gid) in builder.members:
                        home = (builder, column_key(builder, gid))
                        break
            found.append((home, token))
        out.fixups.append((anchor, found))
    return [cur] if cur is not None else []


def read(result, keep=None, prepared_pages=None, preamble_pages=None):
    """Read a saved reading (`PDFResult`) into its holding tables (P3). Only `embedded_text` pages with a saved layout are read. keep: a function of a saved layout
    line id, for the reading of one part of a file (FR-193): only the lines it keeps are read, so the part's rows, columns and anchors are its own, and a page with
    none of its lines is not read and continues no table into or out of the part. prepared_pages: `prepare(result)`, when the pages were prepared already.
    preamble_pages: the pages whose rows are the household table, when the caller knows them (a part reading keeps the preamble's lines but prints one key only);
    else they are the pages before the first account key line when the file prints two or more."""
    out, views, line_pages, found_pages, keys = Out(), {}, {}, [], []
    for page, found in zip(result.pages, prepare(result) if prepared_pages is None else prepared_pages):
        if found is None:
            found_pages.append(None)
            continue
        number, view, lines = found
        views[number] = view
        line_pages.update({line.id: number for line in page.layout.lines})
        owned = None if keep is None else {line.index for line in lines if any(keep(line_id) for line_id in view.lines([word.id for word in line.words]))}
        if owned is not None and not owned:
            found_pages.append(None)
            continue
        klass = {}
        for line in lines:
            if owned is not None and line.index not in owned:
                klass[line.index] = ("skip", None)
                continue
            klass[line.index] = classify(line)
            last_four = key_of_line(line_text(line))
            if last_four is not None:
                keys.append(KeyLine(number, (view.lines([line.words[0].id]) or [""])[0], last_four))
        found_pages.append((number, view, lines, klass))
    first_key = min((key.page for key in keys), default=None)
    preamble = set(preamble_pages) if preamble_pages is not None else {page[0] for page in found_pages if page is not None and len(keys) >= 2 and page[0] < first_key}
    previous, read_pages = [], []
    for page in found_pages:
        if page is None:
            previous = []
            continue
        number, view, lines, klass = page
        read_pages.append(number)
        previous = read_page(number, view, lines, klass, [] if number in preamble else previous, out, number in preamble)
    ids_of = {}
    tables, other = [], []
    for builder in out.builders:
        made = finish(builder, views, ids_of, builder.kind)
        (tables if isinstance(made, HoldingTable) else other).append(made)
    blocks = []
    for info in out.blocks:
        prefix = out.serial("block", info.number)
        gids = sorted({gid for _, found in info.anchors for gid, _ in found if gid is not None},
                      key=lambda gid: sum(span_of(info, gid)) / 2)
        extents = [span_of(info, gid) for gid in gids]
        centres = [sum(extent) / 2 for extent in extents]
        gaps = [right - left for left, right in zip(centres, centres[1:])]
        zones = zones_between(extents, median(gaps) / 2 if gaps else info.view.size * LONE_REACH) if gids else []
        runs = heading_runs(info.view, info.heads, None)
        heads = {}
        for position, (gid, zone) in enumerate(zip(gids, zones), 1):
            info.ids[gid] = f"{prefix}-column-{position}"
            heads[info.ids[gid]] = [text for text, box, _ in runs if in_zone(box, zone)]
        for anchor, found in info.anchors:
            anchor.tokens = {info.ids.get(gid): token for gid, token in reversed(found)}
        blocks.append(SummaryBlock([anchor.line_id for anchor, _ in info.anchors], [anchor for anchor, _ in info.anchors], [info.ids[gid] for gid in gids], heads))
    for anchor, found in out.fixups:
        anchor.tokens = {}
        for home, token in reversed(found):
            column = ids_of[home[0].id].get(home[1]) if home is not None else None
            anchor.tokens[column] = token
    for order, anchor in enumerate(out.anchors):
        anchor.order = order
    candidates = {number for builder in out.builders if builder.kind in ("holdings", "titled") for number in builder.pages}
    unplaced = [item for number, held in sorted(out.unplaced_by_page.items()) if number in candidates for item in held]
    without = [number for number in read_pages if number not in candidates and number not in preamble]
    return HoldingReading(tables, other, out.anchors, blocks, keys, unplaced, without, line_pages, sorted(preamble & set(read_pages)))


def span_of(info, gid):
    """The leftmost left and rightmost right of the block's tokens in a column group."""
    boxes = [token.box for _, found in info.anchors for found_gid, token in found if found_gid == gid]
    return min(box[0] for box in boxes), max(box[2] for box in boxes)


__all__ = ["ANCHOR_WORDS", "COST_HEADS", "GAIN_HEADS", "KEY_WORDS", "OTHER_TABLE_TITLES", "PRICE_HEADS", "QUANTITY_HEADS", "THIS_PERIOD_HEADS", "VALUE_HEADS",
           "Anchor", "HoldingColumn", "HoldingReading", "HoldingRow", "HoldingTable", "Joined", "KeyLine", "OtherTable", "Section", "SummaryBlock", "Unplaced",
           "anchor_kind", "key_of_line", "prepare", "read", "table_title_kind"]
