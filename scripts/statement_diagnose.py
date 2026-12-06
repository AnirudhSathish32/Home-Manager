"""What the reader, the Tables tab and Record's rebuild make of one statement PDF, without printing its text.

Usage:  python scripts/statement_diagnose.py "<path to a statement PDF>" [year] [card]
        python scripts/statement_diagnose.py "<path to a pay stub PDF>" paystub
        python scripts/statement_diagnose.py "<path to a bill PDF>" bill
        python scripts/statement_diagnose.py "<path to a receipt or invoice PDF>" receipt
        python scripts/statement_diagnose.py "<path to an investment statement PDF>" investment

The rebuild places year-less dates in the statement's period; the script uses the whole of `year` (default this year).
`card` runs the table engine as a credit-card statement (positive amounts are charges); the default is a bank statement.

Reads the PDF with this checkout's reader (documents/pdf_reader.py `worker` and `complete_pdf`; a page that needs the vision model
gets a placeholder and is listed, since the script calls no model) into a
temporary folder that is deleted at the end, then runs Record's rebuild (finance/statement_rows.py `rebuild`) on it.
Prints only flags, counts, column roles (date, description, amount, balance), shapes of cells (date, amount, words(n),
blank) and positions as a percentage of the page. Review messages are printed with quotes, dates and amounts replaced by "…".

The last section is the table engine (documents/table_engine.py and finance/statement_tables.py, plan P13, OD-6): per page, each
column's edges and zone as a percentage of the page width, its kind and role, and counts of rows, rejected rows, recorded rows,
anchors, totals, other-table rows and unplaced lines; whether a period was printed, the decided date order and how it was decided,
how each table's roles were decided (chain, summary, headings or the type default), and the first chain-break row number. Each
row the engine turned away is listed with its reason and its runs of words as forms (`form`: digits become 9, codes like CR stay,
other words are counted) at their position as a percentage of the page width. It prints no heading word, description, date or amount.

With `paystub` the file is read as a pay stub and only the pay engine's section is printed (documents/pay_tables.py and finance/paystub_tables.py,
specs/pdf-table-engine-paystubs plan R-A and OD-6): per page, the pay tables found (columns, their edges and zones as a percentage of the page width
and the role decided for each, how the roles were decided, rows, totals, heading lines, the block and whether a partner table sits beside it), the
summary boxes (their columns' roles and how they were decided), other tables set aside, lines placed in no column, the guesses by kind, and how
many pay stubs the file splits into with the number of lines of each. Shapes and counts only: no heading word, label, amount, date or employer.

With `bill` the file is read as a bill and only the bill engine's section is printed (documents/charge_tables.py, finance/bill_tables.py and documents/bill_split.py,
specs/pdf-table-engine-bills FR-127, plan P11): per page, the charge tables found (each column's edges and zone as a percentage of the page width, its kind, the
role decided and how it was decided), counts of rows, totals, section titles (holder titles counted apart), wrapped labels, summary anchors by kind, late-payment
lines, account-name lines (a count; never the name), other-table rows and unplaced lines; the guesses by kind; how many bills the file splits into and the pages of each; per page, which keys it prints (due date,
statement date, account) and whether each equals the open bill's or differs, never a value; and which uncertainty rules of FR-129 fired, by letter. It needs no model
and prints no heading word, label, provider, amount, date or digit of an account. The output holds only words of its own and numbers that count or place things.

With `receipt` the file is read as a receipt or an invoice and only the item engine's section is printed (documents/item_tables.py, finance/receipt_tables.py and
documents/bill_split.py, specs/pdf-table-engine-receipts FR-177, plan P11): per page, the item tables found (each column's edges and zone as a percentage of the page
width, its role and how it was decided), counts of rows, joined lines (by kind), summary anchors by kind, other tables, lines after a total and unplaced lines; the guesses
by kind; for a file with invoice keys, how many invoices it splits into and the pages of each. The first line names the temporary folder the script reads into (deleted at
the end). It needs no model and prints no label, heading word, merchant, amount, date, code or card digit; only words of its own and numbers that count or place things.

With `investment` the file is read as an investment statement and only the holding engine's section is printed (documents/holding_tables.py and
finance/investment_tables.py, specs/pdf-table-engine-investments FR-201, plan P11): the temporary folder the script reads into (named inside the block that deletes it),
then per page the holding tables found (each column's edges and zone as whole percents of the page width, its role and how it was decided), counts of rows, joined
lines, sections, anchors by kind, other tables by kind and unplaced lines; per account whether the checks held (C1 the quantity times price of each row, C2 the printed
holdings total and the ending value, C3 the summary block) as yes, no or not printed, never an amount; the guesses by kind; and how many accounts the file splits into
and their pages. It needs no model and prints no label, heading word, institution, ticker, account digit, amount, quantity or date: only words of its own and counts.
"""
from datetime import date
import json
import math
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from home_manager.documents import bill_split  # noqa: E402
from home_manager.documents.charge_tables import account_holder_of  # noqa: E402
from home_manager.documents.extraction import MAX_BILLS, item_currency  # noqa: E402
from home_manager.documents.layout_context import evidence_lines, native_page, viewer_context  # noqa: E402
from home_manager.documents.page_converters import shared_of  # noqa: E402
from home_manager.documents.paystub_split import stub_parts  # noqa: E402
from home_manager.documents.pdf_reader import complete_pdf, read_result, worker  # noqa: E402
from home_manager.documents.shared_page import printed_grids  # noqa: E402
from home_manager.finance import bill_tables, investment_tables, paystub_tables, receipt_tables, statement_rows, statement_tables  # noqa: E402
from home_manager.finance.pdf_import import PageView, assign, is_heading, native_spec  # noqa: E402
from home_manager.library.storage import digest_file  # noqa: E402
from home_manager.models import vision  # noqa: E402

VISION_STUB = "(not transcribed: this page needs the vision model)"


def no_vision(config, image_path, work=None):
    """A page the reader sends to the vision model (no trustworthy text layer) gets a placeholder line: the script calls no model.
    The table engine reads no rows from such a page; Record leaves it to the model's reading."""
    return vision.VisionText(lines=[(VISION_STUB, None)])


vision.transcribe = no_vision  # complete_pdf imports it when it runs.

DATE = re.compile(r"\d{1,2}[/-]\d{1,2}([/-]\d{2,4})?")
AMOUNT = re.compile(r"[-+(]?[$€£]?\d{1,3}(,\d{3})*\.\d{2}\)?-?")


def shape(text):
    text = text.strip()
    if not text:
        return "blank"
    if DATE.fullmatch(text):
        return "date"
    if AMOUNT.fullmatch(text):
        return "amount"
    return f"words({len(text.split())})"


def form(text):
    """A printed run's form without its value: each digit is 9, a code of up to three capitals (CR, DR, USD) and symbols stay,
    other words are counted. `$1,234.56 CR` gives `$9,999.99 CR`; `SYNTH SHOP 12` gives `words(2) 99`."""
    parts, words = [], 0
    for word in text.split():
        if re.fullmatch(r"[A-Z]{1,3}", word) or not re.search(r"[A-Za-z]", word):
            if words:
                parts.append(f"words({words})")
                words = 0
            parts.append(re.sub(r"\d", "9", word))
        else:
            words += 1
    return " ".join(parts + ([f"words({words})"] if words else [])) or "blank"


def masked(message):
    """Quotes, dates and amounts are the document's; page and row numbers are kept."""
    message = re.sub(r'"[^"]*"', '"…"', message)
    return AMOUNT.sub("…", DATE.sub("…", message))


def pay_section(result):
    """The pay engine's reading of a pay stub PDF (plan R-A, OD-6): counts, roles, shapes and positions only, never a word of the stub."""
    print(f"pages: {len(result.pages)}")
    try:
        pay = paystub_tables.read(result)
    except Exception as exc:  # The type only: an exception's text may quote the document.
        print(f"the pay engine raised {type(exc).__name__}")
        return
    roles = {entry.table_id: entry for entry in pay.roles}
    boxes_by_page = {}
    for box in pay.boxes:
        boxes_by_page.setdefault(box.page, []).append(box)
    guesses = {}
    for guess in pay.guesses:
        guesses[guess.kind] = guesses.get(guess.kind, 0) + 1
    print(f"pay tables: {len(pay.tables)}   other tables: {len(pay.other_tables)}   summary boxes: {len(pay.boxes)}   unplaced lines: {len(pay.unplaced)}"
          f"   pages without a pay table: {pay.pages_without_tables}   pages the engine does not trust: {sorted(paystub_tables.untrusted_pages(pay))}")
    print(f"guesses by kind: {guesses or 'none'}")
    for page in result.pages:
        layout = page.layout
        print(f"\n=== Page {page.number} === method: {page.method}")
        if layout is None:
            print("no layout saved")
            continue
        width = layout.preview_width

        def span(pair, width=width):
            return "edge" if any(math.isinf(value) for value in pair) else f"{100 * pair[0] / width:.1f}–{100 * pair[1] / width:.1f}"
        tables = [table for table in pay.tables if page.number in table.pages]
        others = [table for table in pay.other_tables if page.number in table.pages]
        unplaced = sum(1 for line in pay.unplaced if line.page == page.number)
        print(f"pay tables: {len(tables)}   other tables: {len(others)}   summary boxes: {len(boxes_by_page.get(page.number, []))}   unplaced lines: {unplaced}")
        for table in tables:
            decided = roles[table.id]
            rows = [row for row in table.rows if row.page == page.number]
            totals = [total for total in table.totals if total.page == page.number]
            kinds = {}
            for total in totals:
                kinds[total.kind] = kinds.get(total.kind, 0) + 1
            print(f"  {table.id}: {len(table.columns)} columns, roles decided by: {decided.decided_by}   rows here: {len(rows)}   totals here: {kinds or 'none'}"
                  f"   heading lines: {len(table.headings)}   block: {table.block or 'none'}   partner: {'yes' if table.partner else 'no'}"
                  f"   pages: {table.pages}")
            for column in table.columns:
                print(f"    {column.align:<6} edge {100 * column.edge / width:.1f}%  extent {span(column.extent)}%  zone {span(column.zone)}%"
                      f"  role {decided.roles.get(column.id, 'other')}  heading words: {len(column.labels)}")
        for table in others:
            print(f"  {table.id}: other table, {len(table.columns)} columns, {len([row for row in table.rows if row.page == page.number])} rows here")
        for box in boxes_by_page.get(page.number, []):
            print(f"  {box.id}: summary box, {len(box.columns)} columns, roles {[box.columns.get(column, 'other') for column in box.columns]},"
                  f" decided by: {box.decided_by}, rows: {sorted(box.rows)}")
        if not tables and not boxes_by_page.get(page.number):
            print("  no pay table on this page")
    lines = [line for line in evidence_lines(result) if line.text.strip()]
    try:
        parts = stub_parts(lines)
    except Exception as exc:
        print(f"\nthe split rule raised {type(exc).__name__}")
        return
    print(f"\npay stubs found: {len(parts)}   lines of each: {[last - first for first, last in parts]}   lines in all: {len(lines)}")


ROLE_NAMES = {"unit_price": "rate"}  # The contract's name for the rate column's role.


def bill_section(result):
    """The bill engine's reading of a bill PDF (FR-127, plan P11): counts, roles, shapes and positions only, never a word of the bill."""
    print(f"pages: {len(result.pages)}")
    named = {}  # FR-149: per page, how many lines are account-name lines (specs/bill-total-and-account-holder FR-136); the count only, never the name.
    for line in evidence_lines(result):
        if account_holder_of(line.text):
            page = int(bill_split.PAGE.match(line.id).group(1))
            named[page] = named.get(page, 0) + 1
    try:
        bill = bill_tables.read(result)
    except Exception as exc:  # The type only: an exception's text may quote the document.
        print(f"the bill engine raised {type(exc).__name__}")
        bill = None
    if bill is not None:
        reading = bill.reading
        roles = {entry.table_id: entry for entry in bill.roles}
        guesses = {}
        for guess in bill.guesses:
            guesses[guess.kind] = guesses.get(guess.kind, 0) + 1
        print(f"charge tables: {len(reading.tables)}   other tables: {len(reading.other_tables)}   unplaced lines: {len(reading.unplaced)}"
              f"   pages without a charge table: {reading.pages_without_tables}")
        print(f"guesses by kind: {guesses or 'none'}")
        late = {}
        for line_id in reading.late_lines:
            late[int(bill_split.PAGE.match(line_id).group(1))] = late.get(int(bill_split.PAGE.match(line_id).group(1)), 0) + 1
        for page in result.pages:
            layout = page.layout
            print(f"\n=== Page {page.number} === method: {page.method}")
            if layout is None:
                print("no layout saved")
                continue
            width = layout.preview_width
            view = PageView(shared_of(page))

            def span(pair, width=width):
                return "edge" if any(math.isinf(value) for value in pair) else f"{100 * pair[0] / width:.1f}–{100 * pair[1] / width:.1f}"
            tables = [table for table in reading.tables if page.number in table.pages]
            others = [table for table in reading.other_tables if page.number in table.pages]
            rows = [row for table in tables for row in table.rows if row.page == page.number]
            totals = [total for table in tables for total in table.totals if total.page == page.number]
            titles = [title for table in tables for title in table.titles if title.page == page.number]
            wrapped = sum(1 for row in rows if len({view.row_of[word_id] for word_id in row.word_ids if word_id in view.row_of}) > 1)
            anchors = {}
            for anchor in reading.anchors:
                if anchor.page == page.number:
                    anchors[anchor.kind] = anchors.get(anchor.kind, 0) + 1
            other_rows = sum(1 for table in others for row in table.rows if row.page == page.number)
            unplaced = sum(1 for line in reading.unplaced if line.page == page.number)
            print(f"charge tables: {len(tables)}   rows: {len(rows)}   totals: {len(totals)}   section titles: {len(titles) - sum(title.phone for title in titles)}"
                  f"   holder titles: {sum(title.phone for title in titles)}   wrapped labels: {wrapped}")
            print(f"anchors by kind: {anchors or 'none'}   late-payment lines: {late.get(page.number, 0)}   other tables: {len(others)} ({other_rows} rows)   unplaced lines: {unplaced}"
                  f"   account-name lines: {named.get(page.number, 0)}   due-now lines: {anchors.get('due_now', 0)}")  # FR-149: counts only.
            for table in tables:
                decided = roles[table.id]
                print(f"  {table.id}: {len(table.columns)} columns, roles decided by: {decided.decided_by}   rows here: {len([row for row in table.rows if row.page == page.number])}"
                      f"   heading lines: {len(table.headings)}   pages: {table.pages}")
                for column in table.columns:
                    print(f"    {column.kind:<7} {column.align:<6} edge {100 * column.edge / width:.1f}%  extent {span(column.extent)}%  zone {span(column.zone)}%"
                          f"  role {ROLE_NAMES.get(decided.roles.get(column.id, 'other'), decided.roles.get(column.id, 'other'))}  heading words: {len(column.labels)}")
            if not tables:
                print("  no charge table on this page")
    lines = [line for line in evidence_lines(result) if line.text.strip()]
    try:
        split = bill_split.bill_parts(lines, bill_tables.split_anchors(bill) if bill is not None else None)
    except Exception as exc:
        print(f"\nthe split rule raised {type(exc).__name__}   FR-129 reasons that fired: d")
        return
    pages = bill_split.pages_of(lines)
    if len(split.parts) > MAX_BILLS:  # The caller's rule (FR-129 d): more bills than a file may hold is read as one.
        print(f"\n{len(split.parts)} bills: more than {MAX_BILLS}, so the file is read as one   FR-129 reasons that fired: d")
        return
    bills = []
    for first, last in split.parts:
        numbers = [page for page, start, _ in pages if first <= start < last]
        bills.append(f"{numbers[0]}" if len(numbers) == 1 else f"{numbers[0]}-{numbers[-1]}")
    print(f"\n{len(bills)} bill{'s' if len(bills) != 1 else ''}" + (f": pages {', '.join(bills)}" if len(bills) > 1 else f": pages {bills[0]}"))
    starts = {first for first, _ in split.parts[1:]}
    opened = {}
    for page, start, stop in pages:  # What the split rule compares: a key's value against the one the open bill printed first (FR-128).
        found = {}
        for line in lines[start:stop]:
            key = bill_split.key_of(line)
            if key:
                found.setdefault(key.kind, key.value)
        shown = [f"{bill_split.NAMES[kind]} {'opens' if kind not in opened else 'equal' if opened[kind] == value else 'differs'}" for kind, value in found.items()]
        if start in starts:
            opened = {}
        for kind, value in found.items():
            opened.setdefault(kind, value)
        print(f"  page {page}: keys {', '.join(shown) or 'none'}" + ("   (a bill starts here)" if start in starts else ""))
    letters = sorted({"abc"[[bool(pattern.fullmatch(reason)) for pattern in bill_split.REASONS].index(True)] for reasons in split.reasons.values() for reason in reasons})
    print(f"FR-129 reasons that fired: {', '.join(letters) or 'none'}")


def receipt_section(result):
    """The item engine's reading of a receipt or invoice PDF (FR-177, plan P11): counts, roles, shapes and positions only, never a word of the file."""
    print(f"pages: {len(result.pages)}")
    try:
        items = receipt_tables.read(result)
    except Exception as exc:  # The type only: an exception's text may quote the document.
        print(f"the item engine raised {type(exc).__name__}")
        items = None
    if items is not None:
        reading = items.reading
        roles = {entry.table_id: entry for entry in items.roles}
        guesses = {}
        for guess in items.guesses:
            guesses[guess.kind] = guesses.get(guess.kind, 0) + 1
        print(f"item tables: {len(reading.tables)}   other tables: {len(reading.other_tables)}   unplaced lines: {len(reading.unplaced)}"
              f"   pages without an item table: {reading.pages_without_tables}")
        print(f"guesses by kind: {guesses or 'none'}")
        for page in result.pages:
            layout = page.layout
            print(f"\n=== Page {page.number} === method: {page.method}")
            if layout is None:
                print("no layout saved")
                continue
            width = layout.preview_width

            def span(pair, width=width):
                return "edge" if any(math.isinf(value) for value in pair) else f"{100 * pair[0] / width:.1f}–{100 * pair[1] / width:.1f}"
            tables = [table for table in reading.tables if page.number in table.pages]
            others = [table for table in reading.other_tables if page.number in table.pages]
            rows = [row for table in tables for row in table.rows if row.page == page.number]
            joined = {}
            for row in rows:
                for item in row.joined:
                    joined[item.kind] = joined.get(item.kind, 0) + 1
            anchors = {}
            for anchor in reading.anchors:
                if anchor.page == page.number:
                    anchors[anchor.kind] = anchors.get(anchor.kind, 0) + 1
            other_rows = sum(1 for table in others for row in table.rows if row.page == page.number)
            after = sum(1 for line_id in reading.after_total if int(bill_split.PAGE.match(line_id).group(1)) == page.number)
            unplaced = sum(1 for line in reading.unplaced if line.page == page.number)
            print(f"item tables: {len(tables)}   rows: {len(rows)}   joined lines: {sum(joined.values())} {joined or ''}".rstrip())
            print(f"anchors by kind: {anchors or 'none'}   other tables: {len(others)} ({other_rows} rows)   after-total lines: {after}   unplaced lines: {unplaced}")
            for table in tables:
                decided = roles[table.id]
                print(f"  {table.id}: {len(table.columns)} columns, roles decided by: {decided.decided_by}   rows here: {len([row for row in table.rows if row.page == page.number])}"
                      f"   heading lines: {len(table.headings)}   pages: {table.pages}")
                for column in table.columns:
                    print(f"    {column.kind:<7} {column.align:<6} edge {100 * column.edge / width:.1f}%  extent {span(column.extent)}%  zone {span(column.zone)}%"
                          f"  role {decided.roles.get(column.id, 'other')}  heading words: {len(column.labels)}")
            if not tables:
                print("  no item table on this page")
    lines = [line for line in evidence_lines(result) if line.text.strip()]
    if not any((key := bill_split.key_of(line, True)) is not None and key.kind == "invoice_number" for line in lines):
        print("\nno invoice keys")
        return
    try:
        anchors = receipt_tables.split_anchors(items) if items is not None else None
        split = bill_split.bill_parts(lines, anchors, invoice=True)
    except Exception as exc:
        print(f"\nthe split rule raised {type(exc).__name__}")
        return
    pages = bill_split.pages_of(lines)
    found = []
    for first, last in split.parts:
        numbers = [page for page, start, _ in pages if first <= start < last]
        found.append(f"{numbers[0]}" if len(numbers) == 1 else f"{numbers[0]}-{numbers[-1]}")
    print(f"\n{len(found)} invoice{'s' if len(found) != 1 else ''}: pages {', '.join(found)}")


KIND_WORDS = {"flow": "flows"}  # An anchor kind as the contract names it (SC-189: `flows 4`).


def whole_percent(value, width):
    """A position as a whole percent of the page width (never a decimal: nothing a statement prints can be read back from it); `edge` for the page's own edge."""
    return "edge" if math.isinf(value) else f"{round(100 * value / width)}%"


def whole_span(pair, width):
    return f"{whole_percent(pair[0], width)}–{whole_percent(pair[1], width)}"


def checks_of(part):
    """C1, C2 and C3 of one part (FR-189), each yes, no or not printed, from the engine's own values (no model): C1 the quantity times the price of every row printing both
    with its value (per 100 where the row's price is), C2 the printed holdings total and the ending value against what the holdings add up to, C3 the summary block."""
    summary = part.summary
    periods = summary.periods
    minor = investment_tables.minor_of(part.currency)
    held, rows_seen, ones = 0, 0, []
    for table, roles in zip(part.reading.tables, part.roles):
        by_role = {role: column for column, role in roles.roles.items() if role in ("quantity", "price", "value")}
        for row in table.rows:
            value = row.cells.get(by_role.get("value"))
            if value is not None:
                held += investment_tables.signed(value)
            if len(by_role) == 3 and all(column in row.cells for column in by_role.values()):
                quantity, price = (investment_tables.signed(row.cells[by_role[role]]) for role in ("quantity", "price"))
                places = investment_tables.places_of(row.cells[by_role["price"]])
                ones.append(investment_tables.row_kind(quantity, price, places, investment_tables.signed(row.cells[by_role["value"]]), minor) is not None)
            rows_seen += 1
    cash = investment_tables.value_of(part.cash_apart, periods) if part.cash_apart is not None else 0
    twos = []
    if summary.holdings_total is not None and (printed := investment_tables.value_of(summary.holdings_total, periods)) is not None:
        twos.append(held == printed)
    if summary.ending_value is not None and rows_seen:
        twos.append(held + (cash or 0) + (summary.accrued_value or 0) == summary.ending_value)
    block = investment_tables.block_amounts(summary)
    three = []
    if block is not None and None not in (block.beginning, block.change, block.ending):
        three.append(block.beginning + sum(block.flows) + block.change == block.ending)

    def word(found):
        return "not printed" if not found else "yes" if all(found) else "no"
    return word(ones), word(twos), word(three)


def investment_section(result):
    """The holding engine's reading of an investment statement PDF (FR-201, plan P11): counts, roles, shapes and positions only, never a word of the statement."""
    print(f"pages: {len(result.pages)}")
    lines = [line for line in evidence_lines(result) if line.text.strip()]
    try:
        whole = investment_tables.read(result, item_currency(lines, None))
    except Exception as exc:  # The type only: an exception's text may quote the document.
        print(f"the holding engine raised {type(exc).__name__}")
        return
    try:
        found = investment_tables.account_parts(whole, lines)
        parts = [(part, investment_tables.for_lines(whole, investment_tables.part_line_ids(lines, part))) for part in found.parts]
    except Exception as exc:
        print(f"the account split raised {type(exc).__name__}")
        return
    readings = [reading for _, reading in parts]
    tables = [table for reading in readings for table in reading.reading.tables]
    roles = {entry.table_id: entry for reading in readings for entry in reading.roles}
    others = [table for reading in readings for table in reading.reading.other_tables]
    anchors = [anchor for reading in readings for anchor in reading.reading.anchors]
    unplaced = [line for reading in readings for line in reading.reading.unplaced]
    guesses = {}
    for reading in readings:
        for guess in reading.guesses:
            guesses[guess.kind] = guesses.get(guess.kind, 0) + 1
    print(f"holding tables: {len(tables)}   other tables: {len(others)}   unplaced lines: {len(unplaced)}"
          f"   pages without a holding table: {sorted({page for reading in readings for page in reading.reading.pages_without_tables})}")
    print(f"guesses by kind: {guesses or 'none'}")
    for page in result.pages:
        layout = page.layout
        print(f"\n=== Page {page.number} === method: {page.method}")
        if layout is None:
            print("no layout saved")
            continue
        width = layout.preview_width
        here = [table for table in tables if page.number in table.pages]
        rows = [row for table in here for row in table.rows if row.page == page.number]
        sections = sum(1 for reading in readings for table in reading.reading.tables for section in table.sections
                       if reading.reading.line_pages.get(section.title_line_id) == page.number)
        kinds = {}
        for anchor in anchors:
            if anchor.page == page.number:
                name = KIND_WORDS.get(anchor.kind, anchor.kind.replace("_", " "))
                kinds[name] = kinds.get(name, 0) + 1
        other_kinds = {}
        for table in others:
            if page.number in table.pages:
                other_kinds[table.kind.replace("_", " ")] = other_kinds.get(table.kind.replace("_", " "), 0) + 1
        other_rows = sum(1 for table in others for row in table.rows if row.page == page.number)
        print(f"holding tables: {len(here)}   rows: {len(rows)}   joined lines: {sum(len(row.joined) for row in rows)}   sections: {sections}   unplaced lines: "
              f"{sum(1 for line in unplaced if line.page == page.number)}")
        print(f"anchors by kind: {', '.join(f'{kind} {count}' for kind, count in kinds.items()) or 'none'}   other tables by kind: "
              f"{', '.join(f'{kind} {count}' for kind, count in other_kinds.items()) or 'none'} ({other_rows} rows)")
        for table in here:
            decided = roles[table.id]
            print(f"  {table.id}: {len(table.columns)} columns   rows here: {len([row for row in table.rows if row.page == page.number])}   heading lines: {len(table.headings)}"
                  f"   pages: {table.pages}")
            for column in table.columns:
                print(f"    {column.kind:<7} {column.align:<6} edge {whole_percent(column.edge, width)}  extent {whole_span(column.extent, width)}  zone {whole_span(column.zone, width)}"
                      f"  role {decided.roles.get(column.id, 'other')}  decided by: {decided.decided_by.get(column.id, 'none')}  heading words: {len(column.labels)}")
        if not here:
            print("  no holding table on this page")
    print()
    pages = []
    for part, _ in parts:
        numbers = sorted(part.pages)
        pages.append(f"{numbers[0]}" if len(numbers) == 1 else f"{numbers[0]}-{numbers[-1]}")
    for number, (_, reading) in enumerate(parts, 1):
        c1, c2, c3 = checks_of(reading)
        print(f"account {number} (pages {pages[number - 1]}): C1 {c1}   C2 {c2}   C3 {c3}")
    if len(parts) > 1:
        print(f"{len(parts)} accounts: pages {', '.join(pages)}")
    else:
        print(f"1 account: pages {pages[0]}" + ("" if found.certain else "   (the file prints more account keys than it can split by)"))


ARGUMENTS = sys.argv[1:]
source = Path(ARGUMENTS[0]).resolve()
with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    worker(str(source), folder)
    complete_pdf(folder, config=None, digest=digest_file(source))
    result = read_result(json.loads((folder / "result.json").read_text(encoding="utf-8")))
    if "investment" in ARGUMENTS[1:]:
        print(f"temporary folder: {folder}")  # Named inside the block that deletes it (plan P11); the `receipt` mode names it after.
vision_pages = [page.number for page in result.pages if page.method == "vision_model"]
if vision_pages:
    print(f"pages the vision model would transcribe (not read here; the table engine reads no rows from them): {vision_pages}")

if "paystub" in ARGUMENTS[1:]:
    pay_section(result)
    raise SystemExit(0)

if "bill" in ARGUMENTS[1:]:
    bill_section(result)
    raise SystemExit(0)

if "investment" in ARGUMENTS[1:]:
    investment_section(result)
    raise SystemExit(0)

if "receipt" in ARGUMENTS[1:]:
    print(f"temporary folder: {folder}")  # The folder the script read into: it is deleted when the script ends.
    receipt_section(result)
    raise SystemExit(0)

print("pages:", len(result.pages))
for page in result.pages:
    print(f"\n=== Page {page.number} === method: {page.method}")
    layout = page.layout
    if layout is None:
        print("no layout saved")
        continue
    view = PageView(shared_of(page))
    width, height = layout.preview_width, layout.preview_height
    print(f"flags: {', '.join(layout.issues) or 'none'}   text size: {view.size:.1f} px   native page: {native_page(page)}")
    print(f"native tables: {len(printed_grids(shared_of(page)))}")
    for table in printed_grids(shared_of(page)):
        spec = native_spec(view, table)
        cells = {(cell.row, cell.column): cell.text for cell in table.cells}
        print(f"  {table.id.split('-layout-')[-1]}: {table.row_count} rows × {table.column_count} columns, "
              f"transactions heading: {is_heading(spec.texts)}, roles: {spec.roles}")
        for row in range(1, min(table.row_count, 7)):
            print(f"    row {row}: {[shape(cells.get((row, column), '')) for column in range(table.column_count)]}")
    heading = next((index for index in range(len(view.rows)) if is_heading([text for text, _, _ in view.texts(index)])), None)
    if heading is None:
        print("transactions heading in the visual rows: none")
        continue
    texts = view.texts(heading)
    print(f"transactions heading: visual row {heading} of {len(view.rows)}, y {100 * view.row_baseline[heading] / height:.1f}%, "
          f"roles: {assign([text for text, _, _ in texts])[0]}")
    print("  heading columns (x %):", [f"{100 * left / width:.1f}–{100 * right / width:.1f}" for _, left, right in texts])
    for index in range(max(0, heading - 2), min(len(view.rows), heading + 9)):
        runs = [f"{shape(text)} @{100 * left / width:.0f}–{100 * right / width:.0f}" for text, left, right in view.texts(index)]
        label = "heading" if index == heading else f"{index - heading:+d}"
        print(f"  row {label:>7}: {runs}")

print("\n=== Tables tab ===")
context = viewer_context(result)
print(f"tables shown: {len(context['tables'])}" + ("" if context["tables"] else "  (the tab says no reliable table structure was found)"))

year = int(next((argument for argument in ARGUMENTS[1:] if argument.isdigit()), date.today().year))
print(f"\n=== Record's rebuild (bank statement, period {year}) ===")
reading = statement_rows.Reading(result)
for entry in reading.entries:
    table = entry.table
    print(f"  {table.kind} table on page {table.page}: {table.row_count} rows, roles: {entry.spec.roles if entry.spec else None}, "
          f"read by Record: {table.id in reading.ids}{'   (excluded: balance title or heading)' if table.id in reading.excluded else ''}")
if not reading.entries:
    print("  no tables found")
_, analysis, kept = statement_rows.selected(result, "USD", "negative_is_outflow")
kinds = {table.id: table.kind for table in analysis.tables}
print(f"rows Record takes from the printed columns: {len(kept)}")
for row in kept:
    cells = {role: shape(getattr(row, role)) for role in ("date", "description", "amount")}
    where = f"y {100 * min(PageView(shared_of(result.pages[row.page - 1])).box[w][1] for w in row.word_ids) / result.pages[row.page - 1].layout.preview_height:.1f}%" if row.word_ids else "native cells"
    print(f"  page {row.page} {kinds[row.table_id]} row {row.row} ({where}): {cells}"
          + (f"   rejected: {masked(row.rejected)}" if row.rejected else ""))
built = statement_rows.rebuild(result, statement_type="bank", period_start=f"{year}-01-01", period_end=f"{year}-12-31", currency="USD")
print(f"available: {built.available}   rebuilt pages: {sorted(built.pages)}   rows recorded: {len(built.rows)}   rows dropped: {built.dropped}")
for issue in built.issues:
    print("  review:", masked(issue))
for note in built.notes:
    print("  note:", masked(note))


# --- The table engine (plan P13, OD-6): counts, shapes and positions only ----------------------------------------------------------

BREAK = re.compile(r"Page (\d+) row (\d+): the balance")


def percent(value, width):
    return "edge" if math.isinf(value) else f"{100 * value / width:.1f}"


def span_text(pair, width):
    return f"{percent(pair[0], width)}–{percent(pair[1], width)}"


def engine_section():
    card = "card" in ARGUMENTS[1:]
    print(f"\n=== Table engine ({'card' if card else 'bank'} statement, year {year} for year-less dates) ===")
    try:
        reading = statement_tables.read(result, statement_type="credit_card" if card else "bank", choices={"year": year})
    except Exception as exc:  # The type only: an exception's text may quote the document.
        print(f"the engine raised {type(exc).__name__}")
        return
    if not reading.available:
        print("a page has no saved layout: the engine has nothing to read")
        return
    decided = reading.decided
    print(f"period printed: {'yes' if reading.period else 'no'}   date order: {reading.order or 'undecided'} (decided by: {decided.get('order') or 'nothing'})"
          f"   opening printed: {'yes' if reading.opening_minor is not None else 'no'}   closing printed: {'yes' if reading.closing_minor is not None else 'no'}")
    print(f"rows recorded: {len(reading.rows)}   dropped: {reading.dropped}   review issues: {len(reading.issues)}   year of year-less dates decided by: {decided.get('year') or 'nothing'}")
    breaks = [(int(page), int(row)) for page, row in (match.groups() for match in map(BREAK.match, reading.issues) if match)]
    first = f"page {min(breaks)[0]} row {min(breaks)[1]}" if breaks else "none"
    print(f"first chain-break row: {first}")
    recorded = {}
    for row in reading.rows:
        recorded[row["locator"]["page"]] = recorded.get(row["locator"]["page"], 0) + 1
    for page in result.pages:
        layout = page.layout
        print(f"\n  --- Page {page.number} ---")
        if layout is None:
            print("  no layout saved")
            continue
        width = layout.preview_width
        tables = [table for table in reading.tables if page.number in table.pages]
        unplaced = [line for line in [*reading.unplaced] if line.page == page.number]
        anchors = sum(1 for table in tables for anchor in table.anchors if anchor.page == page.number) \
            + sum(1 for anchor in reading.summary_anchors if anchor.page == page.number)
        totals = sum(1 for table in tables for total in table.totals if total.page == page.number)
        on_page = [(table, [row for row in table.rows if row.page == page.number]) for table in tables]
        rows = sum(len(found) for table, found in on_page if table.kind == "transactions")
        rejected = sum(1 for table, found in on_page if table.kind == "transactions" for row in found if row.reject)
        other = sum(len(found) for table, found in on_page if table.kind != "transactions")
        print(f"  tables: {len(tables)}   rows: {rows}   rejected rows: {rejected}   recorded: {recorded.get(page.number, 0)}   anchors: {anchors}"
              f"   totals: {totals}   other-table rows: {other}   unplaced lines: {len(unplaced)}")
        for table, found in on_page:
            how = decided.get("signs", {}).get(table.id)
            print(f"  {table.id}: kind {table.kind}, pages {table.pages}, {len(found)} rows here, heading lines: {len(table.headings)}"
                  + (f", roles decided by: {how or 'nothing'}" if table.kind == "transactions" else ""))
            for column in table.columns:
                role = reading.roles.get(table.id, {}).get(column.id, "-" if column.kind != "amount" else "undecided")
                print(f"    {column.kind:<6} {column.align:<6} edge {percent(column.edge, width):>5}%  extent {span_text(column.extent, width)}%  "
                      f"zone {span_text(column.zone, width)}%  role {role}  heading words: {len(column.labels)}")
        view = None
        for table, found in on_page:
            for row in (row for row in found if row.reject and table.kind == "transactions"):
                view = view or PageView(shared_of(page))
                print(f"  rejected row {row.row}: {masked(row.reject)}")
                for index in sorted({view.row_of[word_id] for word_id in row.word_ids if word_id in view.row_of}):
                    print(f"    words: {[f'{form(text)} @{100 * left / width:.0f}–{100 * right / width:.0f}%' for text, left, right in view.texts(index)]}")
        if not tables:
            print("  no table on this page")


engine_section()
