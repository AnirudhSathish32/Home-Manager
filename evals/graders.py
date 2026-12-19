"""Deterministic grading of one model result against one case's checked answers. No model judges anything here.

Only checked fields are scored; an unchecked field is never counted right or wrong. Rows are scored only when someone
confirmed the list complete. Rows match as a multiset, so two identical lattes are two rows, and a third is a duplicate.
Every mismatch gets one error category from a fixed list, so reports carry no values.
"""

from collections import Counter, defaultdict, deque
from datetime import date
from decimal import Decimal
import re

from home_manager.core.answers import CRITICAL, ROWS, kind_of, tax_rate
from home_manager.documents.format_parsers import SPOTTING_NO_LOCATION
from home_manager.finance import bill_tables, document_checks, investment_tables, paystub_tables, receipt_tables
from home_manager.finance.splits import printed_code

# The kinds of guess the pay engine and Record record on a pay stub (FR-74), the only names the summary may hold for them.
GUESS_KINDS = (paystub_tables.HEADINGS_OVERRULED, paystub_tables.COLUMNS_GUESSED, paystub_tables.GROUP_GUESSED, paystub_tables.BOX_COLUMNS_GUESSED,
               paystub_tables.SPLIT_CHANGED)
# The kinds of guess the bill engine and Record record on a bill (specs/pdf-table-engine-bills FR-124); split_changed is shared with the pay stubs.
BILL_GUESS_KINDS = (bill_tables.CHARGE_COLUMN, bill_tables.UNCLASSIFIED_ROW, bill_tables.AMOUNT_DUE, bill_tables.SPLIT_CHANGED)
# The kinds of guess the item engine and Record record on a text-PDF receipt or invoice (specs/pdf-table-engine-receipts FR-175); unclassified_row is the bill engine's too.
RECEIPT_GUESS_KINDS = receipt_tables.GUESS_KINDS
# The kinds of guess the holding engine and Record record on a text-PDF investment statement (specs/pdf-table-engine-investments FR-199); unclassified_row is the bill engine's too.
INVESTMENT_GUESS_KINDS = investment_tables.GUESS_KINDS
# A row column that the normalized record names otherwise: a holding's description is its `name` (core/answers.py ROWS).
ROW_ALIASES = {"investment_statement": {"description": "name"}}
FIELD_ERRORS = ("missing", "invented", "sign", "scale", "digit", "date_swap", "year", "wrong_value")
ROW_ERRORS = ("missing_row", "extra_row", "duplicate_row")
# Why a document was not read or extracted: the model's JSON did not parse, broke the schema, or failed the app's
# evidence checks; it was cut off at max_tokens; or the model server failed (loading, memory, context, network).
FAILURE_KINDS = ("parse_fail", "schema_fail", "validator_fail", "truncated", "context_limit", "out_of_memory", "load_fail",
                 "model_timeout", "model_connection", "model_http", "model_stream", "other")
# A token-limited answer retried at the larger budget that ran out again (models/model_client.py request_completion).
TRUNCATED = "final response was incomplete or truncated"
RETRY_BUDGET = 16384
# The app's own words for an answer of the wrong shape ("...did not follow the check-in format", "...does not follow the assistant format").
FORMAT_ERROR = re.compile(r"(?:did not|does not) follow the [\w -]+ format")
# The app's own checks rejecting a well-formed answer (documents/reasoning.validate_interpretation, documents/reviewer.review).
APP_CHECK = re.compile(r"contradicts its findings|cited invalid source evidence|cites missing or altered|lacks supporting evidence|"
                       r"Item breakdown|Itemization status contradicts|must be marked partial|An item line was also")
SUFFIXES = {"inc", "llc", "ltd", "co", "corp", "corporation", "company", "the", "store", "stores", "na", "plc", "gmbh"}


def tokens(text):
    words = re.sub(r"[^0-9a-z&]+", " ", str(text).casefold()).split()
    return [word for word in words if word not in SUFFIXES and not re.fullmatch(r"#?\d{1,5}", word)] or words


def same_name(expected, predicted):
    """Names match ignoring case, punctuation, legal suffixes and store numbers, or when one is the other with words added
    at the end (Costco and Costco Wholesale)."""
    a, b = tokens(expected), tokens(predicted)
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    return a == b or (bool(shorter) and longer[:len(shorter)] == shorter and len("".join(shorter)) >= 4)


def money_error(expected, predicted):
    if predicted == -expected:
        return "sign"
    for power in (1, 2, 3):
        if expected and (predicted == expected * 10**power or predicted * 10**power == expected):
            return "scale"
    a, b = str(abs(expected)), str(abs(predicted))
    if len(a) == len(b) and (sum(x != y for x, y in zip(a, b)) == 1 or sorted(a) == sorted(b)):
        return "digit"
    return "wrong_value"


def date_error(expected, predicted):
    try:
        a, b = date.fromisoformat(expected), date.fromisoformat(predicted)
    except (TypeError, ValueError):
        return "wrong_value"
    if (a.year, a.month, a.day) == (b.year, b.day, b.month):
        return "date_swap"
    if (a.month, a.day) == (b.month, b.day):
        return "year"
    return "wrong_value"


def compare(name, expected, predicted):
    """None when the values agree, else an error category."""
    if expected is None and predicted is None:
        return None
    if predicted is None:
        return "missing"
    if expected is None:
        return "invented"
    kind = kind_of(name)
    if kind == "money":
        if isinstance(predicted, bool) or not isinstance(predicted, int):
            return "wrong_value"
        return None if predicted == expected else money_error(expected, predicted)
    if kind == "date":
        return None if predicted == expected else date_error(expected, predicted)
    if kind == "text":
        return None if same_name(expected, predicted) else "wrong_value"
    return None if predicted == expected else "wrong_value"


def row_key(document_type, row):
    """The columns that must agree exactly for two rows to be the same row; descriptions are compared after matching."""
    _, columns = ROWS[document_type]
    return tuple(row.get(name) for name in columns if name != "description")


def match_rows(document_type, expected, predicted):
    """Multiset matching: each expected row takes the first unused predicted row with the same key, preferring one whose
    description also matches. Returns (pairs, missing, extra, duplicate)."""
    unused = list(range(len(predicted)))
    pairs, missing = [], 0
    for row in expected:
        candidates = [index for index in unused if row_key(document_type, predicted[index]) == row_key(document_type, row)]
        if not candidates:
            missing += 1
            continue
        named = [index for index in candidates if same_name(row["description"], predicted[index].get("description") or "")]
        chosen = (named or candidates)[0]
        unused.remove(chosen)
        pairs.append((row, predicted[chosen]))
    matched_keys = {row_key(document_type, row) for row, _ in pairs}
    duplicate = sum(1 for index in unused if row_key(document_type, predicted[index]) in matched_keys)
    return pairs, missing, len(unused) - duplicate, duplicate


def failure_kind(error, attempts=()):
    """One FAILURE_KINDS entry for a stage that failed, from its error text and its recorded model attempts."""
    error = error or ""
    if "switching models" in error:
        return "load_fail"
    if "insufficient memory" in error:
        return "out_of_memory"
    if "context limit" in error:
        return "context_limit"
    failed = [attempt for attempt in attempts if attempt["status"] == "failed"]
    if failed:
        category = failed[-1]["error_category"] or ""
        # Ran out of tokens even after the larger budget: the main call says so; a rescue call's error is reworded, so its last attempt shows it.
        if TRUNCATED in error or (category == "invalid_or_truncated_output" and (failed[-1].get("params") or {}).get("max_tokens") == RETRY_BUDGET):
            return "truncated"
        return {"timeout": "model_timeout", "connection": "model_connection", "invalid_stream": "model_stream"}.get(
            category, "model_http" if category.startswith("http_") else "other")
    if attempts and attempts[-1]["finish_reason"] == "length":
        return "truncated"
    if "json_invalid" in error or SPOTTING_NO_LOCATION in error:  # The second: a spotting reply without location tokens (docs/evals.md "Reading formats").
        return "parse_fail"
    if "output failed validation" in error or "did not match the full-text schema" in error or FORMAT_ERROR.search(error):
        return "schema_fail"
    if "failed validation" in error or APP_CHECK.search(error):
        return "validator_fail"
    return "other"


def arithmetic(kind, record):
    """Whether the model's own numbers add up (rows to the subtotal or closing balance, pay lines to gross and net pay).
    Needs no answers, so it also measures documents nobody checked. None when the record prints too little to check."""
    def known(*values):
        return all(isinstance(value, int) and not isinstance(value, bool) for value in values)

    checks = []
    if kind == "receipt":
        # As the app checks it (finance/document_checks.py, documents/extraction.py): a summary charge (Shipping) is printed outside the subtotal and added to the
        # total, and an order discount comes off the subtotal or the total, whichever the print says (splits.discount_off). A receipt printing neither is checked as before.
        items = record.get("items") or []
        goods, charges = document_checks.goods(items), document_checks.summary_charges(items)
        lines = [item.get("line_total_minor") for item in goods]
        subtotal, tax, tip, total = (record.get(name) for name in ("subtotal_minor", "tax_minor", "tip_minor", "total_minor"))
        discount = record.get("discount_minor")
        amounts = {"subtotal_minor": subtotal, "tax_minor": tax, "tip_minor": tip, "total_minor": total, "discount_minor": discount if known(discount) else None, "charges": charges}
        off, inside = document_checks.discount_parts(amounts)
        if lines and known(subtotal, *lines) and not any(item.get("discount_minor") for item in goods):
            checks.append(sum(lines) - inside == subtotal)
        if known(subtotal, total):
            checks.append(subtotal + charges + (tax if known(tax) else 0) + (tip if known(tip) else 0) - off == total)
    elif kind in ("bank_statement", "credit_card_statement"):
        card = kind == "credit_card_statement"
        amounts = [row.get("amount_minor") for row in record.get("transactions") or []]
        opening = record.get("previous_balance_minor" if card else "opening_balance_minor")
        closing = record.get("statement_balance_minor" if card else "closing_balance_minor")
        if known(opening, closing, *amounts):
            checks.append((opening - sum(amounts) if card else opening + sum(amounts)) == closing)
    elif kind == "paystub":
        lines = record.get("lines") or []
        gross, net = record.get("gross_pay_minor"), record.get("net_pay_minor")
        earnings = [line.get("current_minor") for line in lines if line.get("line_group") == "earnings"]
        taken = [line.get("current_minor") for line in lines if line.get("line_group") in ("pre_tax", "tax", "post_tax")]
        if earnings and known(gross, *earnings):
            checks.append(sum(earnings) == gross)
        if lines and known(gross, net, *taken):
            checks.append(gross - sum(taken) == net)
    elif kind == "bill":  # The lines make up the new charges (docs/money.md "Bills and their lines").
        lines = [item.get("line_total_minor") for item in record.get("items") or []]
        if lines and known(record.get("total_minor"), *lines):
            checks.append(sum(lines) == record["total_minor"])
    return all(checks) if checks else None


def table_reader(answers, rebuild, unplaced=None, failed=False):
    """How one table reader did on a text-PDF statement (specs/pdf-table-engine FR-34). `rebuild` is the reader's `Rebuild`: its rows are
    in the order printed, with posted_date and a signed amount_minor (money out negative, for a card statement too). Counts only, no values.

    rows       the printed rows the donor confirmed (the answers' row list)
    recorded   the rows the reader recorded
    exact      printed rows recorded with exactly the right date and signed amount (so the right direction); a repeated row counts once each
    reconciled whether the recorded rows take the answers' opening balance to the answers' closing one (a card statement's previous
               balance to its new balance); None when either balance is not among the checked answers
    dropped    what the reader itself counted as read but not recorded (rejected rows, undated rows, and the engine's unplaced lines). The old
               reader counts no line it never took for a row, so this is not comparable between the two readers
    unplaced   printed lines the engine found no column for and listed (None for the old reader, which names none)
    failed     the reader raised, so it recorded nothing
    """
    expected = Counter((row["posted_date"], row["amount_minor"]) for row in answers.rows)
    recorded = [] if failed else rebuild.rows
    exact = sum((expected & Counter((row["posted_date"], row["amount_minor"]) for row in recorded)).values())
    card = answers.document_type == "credit_card_statement"
    names = ("previous_balance_minor", "statement_balance_minor") if card else ("opening_balance_minor", "closing_balance_minor")
    opening, closing = (answers.fields[name].value if answers.fields[name].state != "unchecked" else None for name in names)
    reconciled = None
    if isinstance(opening, int) and isinstance(closing, int):
        moved = sum(row["amount_minor"] for row in recorded)
        reconciled = not failed and (opening - moved if card else opening + moved) == closing
    return {"rows": len(answers.rows), "recorded": len(recorded), "exact": exact, "reconciled": reconciled,
            "dropped": 0 if failed else rebuild.dropped, "unplaced": unplaced, "failed": failed}


RECEIPT_ROW_COUNTS = ("items", "on_row", "split_rows", "amount_only", "amount_missing", "whole")
NEAR = 2  # A price read this many lines from its item's name is split from it: on the next line, or after a side line below it.


def receipt_reader(rows, lines, failed=False):
    """docs/evals.md "Receipt items on their printed row": whether the reading kept each checked receipt item on one line. `rows` is the answers' item
    rows; `lines` is the reading's lines in order, each (text, the set of amounts printed on it as absolute minor units). No model is involved.
    Counts only, no values.

    items          checked items with a nonzero amount (a $0.00 side line could sit on any line, so it proves nothing)
    on_row         items whose amount was read on a line that also holds their name
    split_rows     items whose amount was read only on a line of its own, within two lines of their name: the row was split
    amount_only    items whose amount was read but their name was found on no line near it (a name the donor reworded can't be placed)
    amount_missing items whose amount was read on no line
    whole          1 when the receipt has items and every one is on_row
    failed         the lines could not be counted

    Each line holds one item's amount at most, so two identical lattes need two lines. Items on their row are placed first.
    """
    priced = [] if failed else [(set(tokens(row["description"])), abs(row["line_total_minor"])) for row in rows if row.get("line_total_minor")]
    out = {key: 0 for key in RECEIPT_ROW_COUNTS} | {"items": len(priced) if not failed else sum(bool(row.get("line_total_minor")) for row in rows),
                                                    "failed": failed}
    if failed:
        return out
    words = [set(tokens(text)) for text, _ in lines]

    def named(index, name):
        return bool(name) and 2 * len(name & words[index]) >= len(name)

    used, apart = set(), []
    for name, amount in priced:
        index = next((index for index, (_, amounts) in enumerate(lines) if index not in used and amount in amounts and named(index, name)), None)
        if index is None:
            apart.append((name, amount))
        else:
            used.add(index)
            out["on_row"] += 1
    for name, amount in apart:
        holding = [index for index, (_, amounts) in enumerate(lines) if index not in used and amount in amounts]
        near = [index for index in holding if any(named(other, name) for other in range(max(0, index - NEAR), min(len(lines), index + NEAR + 1))
                                                   if other != index)]
        if not holding:
            out["amount_missing"] += 1
            continue
        used.add((near or holding)[0])
        out["split_rows" if near else "amount_only"] += 1
    out["whole"] = int(bool(priced) and out["on_row"] == len(priced))
    return out


def label_key(text):
    return " ".join((text or "").casefold().split())


def pay_reader(stubs, rows, split_right, unplaced=None, failed=False):
    """How the pay engine did on a text-PDF pay stub file (specs/pdf-table-engine-paystubs FR-71). `stubs` is the answers of each pay stub in file
    order (Case.stubs); `rows` is what the engine placed, in the order printed: (label, this period, year to date) in minor units, a value None
    where it had no cell for it; `split_right` is whether its parts are the file's stubs (`split_is_right`). Counts only, no values.

    Each answer line (in file order) takes the first unused row with the same label, ignoring case and spacing; taxes and deductions are
    compared by magnitude, as the answers keep them.

    stubs      pay stubs the file holds (the answers)
    values     the answers' this-period and year-to-date values (a blank cell is no value)
    exact      values the engine placed exactly right
    left_out   values the engine placed nowhere: no row with the label, or no value in its cell
    checkable  stubs whose answers include gross and net pay, so their lines can be added up
    checks_held checkable stubs whose every this-period value was placed and add up to the answers' gross and net pay
    unplaced   printed lines the engine found no column for and listed
    split_right 1 when the engine made as many parts as the file has stubs, each holding its stub's net pay amount; else 0
    failed     the engine raised, so it placed nothing
    """
    unused = [] if failed else list(rows)
    out = {"stubs": len(stubs), "values": 0, "exact": 0, "left_out": 0, "checkable": 0, "checks_held": 0, "unplaced": unplaced,
           "split_right": int(bool(split_right) and not failed), "failed": failed}
    for answers in stubs:
        sums, complete = {"gross": Decimal(0), "taken": Decimal(0)}, True
        for line in answers.rows or []:
            found = next((row for row in unused if label_key(row[0]) == label_key(line["description"])), None)
            if found is not None:
                unused.remove(found)
            group = line["line_group"]
            for column, value in (("current", line["current_minor"]), ("ytd", line["ytd_minor"])):
                if value is None:
                    continue
                got = None if found is None else found[1 if column == "current" else 2]
                got = got if got is None or group == "earnings" else abs(got)
                out["values"] += 1
                if got is None:
                    out["left_out"] += 1
                    if column == "current":
                        complete = False
                else:
                    out["exact"] += got == value
                    if column == "current":
                        if group == "earnings":
                            sums["gross"] += got
                        elif group != "employer_paid":
                            sums["taken"] += got
        gross, net = (answers.fields[name].value if answers.fields[name].state != "unchecked" else None for name in ("gross_pay_minor", "net_pay_minor"))
        if isinstance(gross, int) and isinstance(net, int):
            out["checkable"] += 1
            out["checks_held"] += complete and sums["gross"] == gross and sums["gross"] - sums["taken"] == net
    return out


TOTAL_COUNTS = ("account_holder_read", "due_now", "amount_due_total")  # FR-149: counts of bills, never a name, label, amount or date.


def bill_reader(bills, rows, parts, reasons=0, unplaced=None, failed=False, totals=None):
    """How the bill engine did on a text-PDF bill file (specs/pdf-table-engine-bills FR-124). `bills` is the answers of each bill in file order
    (Case.stubs); `rows` is the charge amount the engine placed on each row, in minor units as printed (a credit by magnitude: Record signs it by its kind);
    `parts` is the list of each part's printed amounts (sets of minor units) under the split rule (documents/bill_split.bill_parts); `reasons` is how many of its
    parts carry an FR-129 review reason. Counts only, no values.

    Each answer line takes the first unused row whose charge equals its line total (by magnitude); the printed label is not the answer's description, so the
    amount is what matches.

    documents    1 per file (the file the engine read)
    lines        the answers' charge lines
    exact        lines the engine placed with exactly the right charge
    left_out     lines the engine placed nowhere
    checkable    bills whose answers include the new charges, so their lines can be added up
    checks_held  checkable bills whose every line was placed and whose lines add up to the answers' new charges (the lines check; the carried check
                 needs the previous balance and payments, which the answers don't hold)
    unplaced     printed lines the engine found no column for and listed
    files_split  1 when the file holds several bills or the rule cut it into several
    split_right  1 when files_split and the rule made as many parts as the file has bills, each holding its bill's amount due
    split_review 1 when the rule raised an FR-129 review reason on any part
    failed       the engine raised, so it placed nothing
    account_holder_read  bills (parts) with an account-name line, so an account holder is read from it (FR-136)
    due_now              bills (parts) printing a due-now line (FR-141)
    amount_due_total     of those, bills whose answer's amount due is the printed total the reading settles on (FR-142), not the due-now part
    """
    unused = [] if failed else [abs(value) for value in rows]
    out = {"lines": 0, "exact": 0, "left_out": 0, "checkable": 0, "checks_held": 0, "unplaced": unplaced, "files_split": int(len(bills) > 1 or len(parts) > 1),
           "split_right": 0, "split_review": int(bool(reasons)), "failed": failed, **{name: (totals or {}).get(name, 0) for name in TOTAL_COUNTS}}
    for answers in bills:
        total, complete = Decimal(0), True
        for line in answers.rows or []:
            value = line["line_total_minor"]
            if value is None:
                continue
            out["lines"] += 1
            if abs(value) in unused:
                unused.remove(abs(value))
                out["exact"] += 1
                total += value
            else:
                out["left_out"] += 1
                complete = False
        new = answers.fields["total_minor"].value if answers.fields["total_minor"].state != "unchecked" else None
        if isinstance(new, int):
            out["checkable"] += 1
            out["checks_held"] += complete and total == new
    out["split_right"] = int(out["files_split"] and bill_split_is_right(bills, parts) and not failed)
    return out


def receipt_table_reader(documents, rows, charges, parts=None, unplaced=None, failed=False, invoice=False):
    """How the item engine did on a text-PDF receipt or invoice file (specs/pdf-table-engine-receipts FR-175). `documents` is the answers of each receipt or invoice of
    the file in file order (Case.stubs); `rows` is the line total the engine placed on each item row, `charges` the amounts it read from the summary lines it also
    records as lines (a summary charge and, on an invoice, an order discount and tax), all in minor units as printed (a receipt's signed, an invoice's by magnitude:
    Record signs an invoice's by its line kind); `parts` is the list of each part's printed amounts under the invoice split rule (None for a receipt, which the model
    splits). Counts only, no values.

    documents    1 per file (the file the engine read)
    lines        the answers' lines
    exact        lines the engine placed with exactly the right amount
    left_out     lines the engine placed nowhere
    checkable    receipts whose answers give a subtotal, invoices whose answers give a total
    checks_held  checkable documents whose every line was placed and whose item rows add up to the answers' subtotal (an invoice: whose lines add up to its total)
    unplaced     printed lines the engine found no column for and listed
    files_split  1 when the file holds several invoices or the rule cut it into several
    split_right  1 when files_split and the rule made as many parts as the file has invoices, each holding its invoice's total
    failed       the engine raised, so it placed nothing
    """
    unused = [] if failed else [abs(value) if invoice else value for value in [*rows, *charges]]
    out = {"lines": 0, "exact": 0, "left_out": 0, "checkable": 0, "checks_held": 0, "unplaced": unplaced, "files_split": int(invoice and (len(documents) > 1 or len(parts or ()) > 1)),
           "split_right": 0, "failed": failed}
    placed = 0 if failed else sum(rows)
    for answers in documents:
        complete, total = True, 0
        for line in answers.rows or []:
            value = line["line_total_minor"]
            if value is None:
                continue
            out["lines"] += 1
            key = abs(value) if invoice else value
            if key in unused:
                unused.remove(key)
                out["exact"] += 1
                total += value
            else:
                out["left_out"] += 1
                complete = False
        name = "total_minor" if invoice else "subtotal_minor"
        wanted = answers.fields[name].value if answers.fields[name].state != "unchecked" else None
        if isinstance(wanted, int):
            out["checkable"] += 1
            out["checks_held"] += complete and (total if invoice else placed) == wanted
    out["split_right"] = int(out["files_split"] and not failed and parts is not None and invoice_split_is_right(documents, parts))
    return out


def investment_table_reader(documents, parts, failed=False):
    """How the holding engine did on a text-PDF investment statement file (specs/pdf-table-engine-investments FR-199). `documents` is the answers of each account of the file in
    file order (Case.stubs); `parts` is what the engine read of each part (`finance/investment_tables.account_parts`, each read again on its own lines), in file order: a dict
    with `rows` (each holding it placed, as (value, quantity text, product held), the value in minor units as printed and the quantity as printed, None where the table prints
    none; cash printed apart is one more, with no quantity), `accrued` and `ending` (minor units, None when not printed) and `unplaced` (a count). Counts only, no values.

    documents    1 per file (the file the engine read)
    holdings     the answers' holdings
    exact        holdings the engine placed with exactly the right value and, where the answers give a quantity, the right quantity
    left_out     holdings the engine placed nowhere right
    checkable    accounts whose answers give an ending value
    checks_held  checkable accounts whose every holding was placed and whose placed values and accrued interest add up to the answers' ending value (C2)
    products_held  exact holdings whose printed quantity, price and value agree within the price's rounding (C1)
    with_issues  1 when the run's record put the file in review (added by the run, from the publication)
    unplaced     printed lines the engine found no column for and listed
    failed       the engine raised, so it placed nothing
    files_split  1 when the file holds several accounts or the rule cut it into several
    split_right  1 when files_split and the rule made as many parts as the file has accounts, each with its account's ending value
    """
    parts = [] if failed else parts
    out = {"holdings": 0, "exact": 0, "left_out": 0, "checkable": 0, "checks_held": 0, "products_held": 0, "unplaced": None if failed else sum(part["unplaced"] for part in parts),
           "files_split": int(len(documents) > 1 or len(parts) > 1), "split_right": 0, "failed": failed}
    paired = len(parts) == len(documents)
    pool = [list(row) for part in parts for row in part["rows"]]  # A file split wrong still has every placed holding counted once.
    for number, answers in enumerate(documents):
        mine = [list(row) for row in parts[number]["rows"]] if paired else pool
        complete, total = True, 0
        for row in answers.rows or []:
            out["holdings"] += 1
            found = next((placed for placed in mine if placed[0] == row["value_minor"] and (row["quantity"] is None or placed[1] == row["quantity"])), None)
            if found is None:
                out["left_out"] += 1
                complete = False
                continue
            mine.remove(found)
            out["exact"] += 1
            out["products_held"] += bool(found[2])
            total += found[0]
        wanted = answers.fields["ending_value_minor"].value if answers.fields["ending_value_minor"].state != "unchecked" else None
        if isinstance(wanted, int):
            out["checkable"] += 1
            accrued = parts[number]["accrued"] if paired and parts[number]["accrued"] is not None else 0
            out["checks_held"] += paired and complete and total + sum(row[0] for row in mine) + accrued == wanted  # Extra placed rows (the engine's, no answer's) count too.
    ends = [answers.fields["ending_value_minor"].value if answers.fields["ending_value_minor"].state != "unchecked" else None for answers in documents]
    out["split_right"] = int(bool(out["files_split"]) and not failed and paired and all(end is None or end == part["ending"] for end, part in zip(ends, parts)))
    return out


def invoice_split_is_right(invoices, parts):
    """Whether the split rule's parts are the file's invoices: as many parts as invoices, and part k's printed amounts include invoice k's total. `parts` is the list of
    each part's amounts as minor units (sets)."""
    totals = [invoice.fields["total_minor"].value if invoice.fields["total_minor"].state != "unchecked" else None for invoice in invoices]
    return len(parts) == len(invoices) and all(total is None or total in amounts for total, amounts in zip(totals, parts))


def bill_split_is_right(bills, parts):
    """Whether a rule's parts are the file's bills: as many parts as bills, and part k's printed amounts include bill k's amount due. `parts` is the list of
    each part's amounts as minor units (sets)."""
    dues = [bill.fields["amount_due_minor"].value if bill.fields["amount_due_minor"].state != "unchecked" else None for bill in bills]
    return len(parts) == len(bills) and all(due is None or due in amounts for due, amounts in zip(dues, parts))


def split_is_right(stubs, parts):
    """Whether a reader's parts are the file's stubs: as many parts as stubs, and part k's printed amounts include stub k's net pay. `parts` is
    the list of each part's amounts as minor units (sets)."""
    nets = [stub.fields["net_pay_minor"].value if stub.fields["net_pay_minor"].state != "unchecked" else None for stub in stubs]
    return len(parts) == len(stubs) and all(net is None or net in amounts for net, amounts in zip(nets, parts))


def values_right(grades):
    """Whether every money value of a stub came out right: its pay lines found once each with the right group, this period and year to date,
    and every checked money field. None when its rows were not confirmed complete, so nothing can be said (the guess goes unjudged)."""
    if grades is None or not grades["rows"]["scored"]:
        return None
    rows = grades["rows"]
    return (rows["matched"] == rows["expected"] == rows["predicted"]
            and all(field["correct"] for name, field in grades["fields"].items() if field["checked"] and name.endswith("_minor")))


def merge_grades(parts):
    """One grades dict for a file of several pay stubs: a field is right when it is right in every stub that checked it, rows and counts add up,
    and the file is perfect only when every stub is."""
    fields = {}
    for name in parts[0]["fields"]:
        checked = [part["fields"][name] for part in parts if part["fields"][name]["checked"]]
        fields[name] = ({"checked": False, "correct": None, "error": None} if not checked else
                        {"checked": True, "correct": all(field["correct"] for field in checked),
                         "error": next((field["error"] for field in checked if field["error"]), None),
                         "state": "fixed" if any(field["state"] == "fixed" for field in checked) else "correct"})
    scored = all(part["rows"]["scored"] for part in parts)
    rows = ({"scored": True, **{key: sum(part["rows"][key] for part in parts) for key in ("expected", "predicted", "matched", "missing", "extra", "duplicate",
                                                                                              "description_errors")}} if scored else {"scored": False})
    fully = all(part["document"]["fully_checked"] for part in parts)
    perfect = all(part["document"]["perfect"] for part in parts) if fully else None
    checks = [part["arithmetic"] for part in parts if part["arithmetic"] is not None]
    return {"fields": fields, "rows": rows, "document": {"checked_fields": sum(1 for field in fields.values() if field["checked"]),
                                                          "fully_checked": fully, "perfect": perfect}, "arithmetic": all(checks) if checks else None}


def grade_stubs(stubs, records):
    """(grades, per-stub grades) of a pay stub file's records against its stubs' answers, in order. A different number of records than stubs is a
    split miss (the file was split wrong): the case is graded as if nothing was read, and no stub is judged on its own (per-stub is None)."""
    if len(records) != len(stubs):
        return grade(stubs[0], None), None
    each = [grade(answers, record) for answers, record in zip(stubs, records)]
    return (each[0] if len(each) == 1 else merge_grades(each)), each


def guess_counts(records, each):
    """{kind: {"made": n, "right": n}} of the guesses recorded on a pay stub, bill, receipt or invoice file's records (details.guesses, FR-74, FR-124, FR-175). A guess is right when the
    values it chose equal the answers: the stub's money values are all right (`values_right`). Guesses on a stub that cannot be judged (no
    per-stub grades, or its rows not confirmed complete) are not counted. Kinds are the engine's fixed list, so nothing else is recorded."""
    counts = {}
    for record, grades in zip(records, each or []):
        right = values_right(grades)
        if right is None:
            continue
        for guess in ((record or {}).get("details") or {}).get("guesses") or []:
            if (guess.get("kind") in GUESS_KINDS or guess.get("kind") in BILL_GUESS_KINDS or guess.get("kind") in RECEIPT_GUESS_KINDS
                    or guess.get("kind") in INVESTMENT_GUESS_KINDS):
                entry = counts.setdefault(guess["kind"], {"made": 0, "right": 0})
                entry["made"] += 1
                entry["right"] += right
    return counts


def score(grades):
    """A case's share of checked fields and expected rows that came out right, 0 to 1; None when nothing was checked."""
    if grades is None:
        return 0.0
    fields = [field for field in grades["fields"].values() if field["checked"]]
    right, total = sum(1 for field in fields if field["correct"]), len(fields)
    rows = grades["rows"]
    if rows["scored"]:
        # Extra and duplicated rows cost as much as missing ones: the denominator is the larger list.
        right += rows["matched"] - rows["description_errors"]
        total += max(rows["expected"], rows["predicted"])
    return right / total if total else None


def _occurrences(expected, predicted):
    """Expected index to candidate index, consuming equal keys in source order."""
    available = defaultdict(deque)
    for index, key in enumerate(predicted):
        available[key].append(index)
    return {i: available[key].popleft() for i, key in enumerate(expected) if available[key]}


def _item_identity(item):
    total = item.get("line_total_minor")
    return item.get("description"), total if type(total) is int else object()


def _tax_value(name, value):
    if name == "code":
        return printed_code(value) if value is None or isinstance(value, str) else object()
    if value is None:
        return None
    if name == "rate_text":
        if isinstance(value, str):
            try:
                return Decimal(tax_rate(value).removesuffix("%"))
            except ValueError:
                pass
        return object()
    return value if type(value) is int else object()


def grade_receipt_tax(answers, record):
    """Independent counts only. Candidate tax_coverage maps whole marks to candidate line indices."""
    tax = answers.tax
    items, lines = record.get("items") or [], record.get("tax_lines") or []
    rows = _occurrences(map(_item_identity, answers.rows or []), map(_item_identity, items))
    pairs = _occurrences((line.code.value for line in tax.lines), (_tax_value("code", line.get("code")) for line in lines))

    marks = {"right": 0, "checked": 0}
    for mark in tax.marks:
        if mark.state != "unchecked":
            marks["checked"] += 1
            if mark.row in rows and (_tax_value("code", items[rows[mark.row]].get("tax_code")) or None) == mark.value:
                marks["right"] += 1

    components = {name: {"right": 0, "checked": 0} for name in ("code", "rate_text", "taxable_minor", "amount_minor")}
    for i, line in enumerate(tax.lines):
        for name, answer in line:
            if answer.state == "unchecked":
                continue
            components[name]["checked"] += 1
            if i in pairs and _tax_value(name, lines[pairs[i]].get(name)) == _tax_value(name, answer.value):
                components[name]["right"] += 1

    # An unmatched candidate target must never disappear into an explicit empty assignment.
    targets = {candidate: expected for expected, candidate in pairs.items()}
    predictions = {printed_code(key): refs for key, refs in (record.get("tax_coverage") or {}).items() if isinstance(key, str)}
    coverage = {"checked": len(tax.coverage), "predicted": 0, "missing": 0, "right": 0}
    for assignment in tax.coverage:
        if assignment.mark not in predictions:
            coverage["missing"] += 1
            continue
        coverage["predicted"] += 1
        if {targets.get(index) for index in predictions[assignment.mark]} == set(assignment.lines):
            coverage["right"] += 1

    counts = {"marks": marks, "components": components, "coverage": coverage}
    if tax.lines_complete:
        counts["lines"] = {"expected": len(tax.lines), "predicted": len(lines),
                           "missing": len(tax.lines) - len(pairs), "extra": len(lines) - len(pairs)}
    return counts


def grade(answers, record):
    """Scores for one case. record is the normalized result (None when nothing was read or extracted)."""
    record = record or {}
    kind = answers.document_type
    fields = {}
    for name in CRITICAL[kind]:
        answer = answers.fields[name]
        if answer.state == "unchecked":
            fields[name] = {"checked": False, "correct": None, "error": None}
            continue
        error = compare(name, answer.value, record.get(name))
        fields[name] = {"checked": True, "correct": error is None, "error": error, "state": answer.state}
    key, columns = ROWS[kind]
    rows = {"scored": False}
    if answers.rows_complete and answers.rows is not None:
        alias = ROW_ALIASES.get(kind, {})
        predicted = [{name: row.get(alias.get(name, name)) for name in columns} for row in record.get(key) or []]
        pairs, missing, extra, duplicate = match_rows(kind, answers.rows, predicted)
        description_errors = sum(1 for want, got in pairs if not same_name(want["description"], got.get("description") or ""))
        rows = {"scored": True, "expected": len(answers.rows), "predicted": len(predicted), "matched": len(pairs), "missing": missing,
                "extra": extra, "duplicate": duplicate, "description_errors": description_errors}
    checked = [field for field in fields.values() if field["checked"]]
    fully_checked = len(checked) == len(fields) and rows["scored"]
    perfect = None
    if fully_checked:
        perfect = (all(field["correct"] for field in checked) and rows["matched"] == rows["expected"] == rows["predicted"]
                   and rows["description_errors"] == 0)
    return {"fields": fields, "rows": rows, "document": {"checked_fields": len(checked), "fully_checked": fully_checked, "perfect": perfect},
            "arithmetic": arithmetic(kind, record) if record else None}
