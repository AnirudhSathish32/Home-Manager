"""Canonical ledger writes: accounts, merchants, de-duplicated transactions, evidence and review.

Only validated, normalized values reach this module. It never parses model text and
never performs floating-point arithmetic.
"""

from collections import Counter
from dataclasses import asdict
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
import logging
import re
from typing import Literal
import unicodedata
import uuid

from pydantic import Field, field_validator, model_validator

from ..core import actor
from ..core.categories import LINE_KINDS, RECEIPT_CATEGORIES, RENT_LINE_KINDS, RENT_LINE_TYPES, receipt_category
from ..core.formats import TABLES, extension
from ..core.logs import log_failure
from ..core.money import amount_text, currency_code, format_minor, money, to_minor
from ..core.paths import safe_path
from ..core.trace import NULL
from ..documents.pdf_layout import PDF_EVIDENCE_BYTES
from ..documents.pdf_reader import PDFResult, read_result
from ..documents.receipt_schema import StrictModel
from ..library.storage import digest_file, now
from . import document_checks, paystub, pdf_import, splits, statement_tables
from .tabular import MAX_BYTES, MappingError, parse_transactions, preview

log = logging.getLogger(__name__)

PDF_INTEGRITY = "Preserved evidence failed its integrity check. Nothing was imported."
ENGINE_FAULT = "This PDF's rows couldn't be read from its printed columns. Read it again, or use Record."
PDF_ONLY = "Year, date order, sign, ticks and table choices apply to PDF files only."
# What must still be chosen before a PDF import (pdf_import.Analysis.required), as the refusal and the dialog say it.
REQUIRED = {"year": "Choose the year: these dates print no year, or only two digits.",
            "date_format": "Choose the date order: day first or month first.",
            "sign": "Choose whether positive amounts are money in or money out for this account."}
REVIEW_STATES = ("proposed", "needs_review", "verified", "rejected")
ACCOUNT_TYPES = ("checking", "savings", "credit_card", "brokerage", "loan", "other")
ACCOUNT_ORIGINS = ("user", "record", "family")
US_STATES = frozenset("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
# A bill is a receipt with document_kind 'bill' (docs/money.md "Bills and their lines"), not a record type of its own.
RECORD_TABLES = {"statement": "statements", "transaction": "transactions", "receipt": "receipts", "income_record": "income_records"}
# Excluded from spending: moving money between the household's own accounts.
NON_SPENDING = ("transfer", "payment")
SPENDING = ("purchase", "fee", "interest", "withdrawal")
# Lines read from a recorded statement the user has not reconciled receipts against yet.
# Rows that also came from an import keep counting.
HELD = "t.origin='extraction' AND EXISTS(SELECT 1 FROM statements s WHERE s.id=t.statement_id AND s.reconciliation='awaiting')"
# Rows that count toward totals: deterministic imports unless rejected; model-extracted
# rows only after the user verifies them; statement lines once their statement is reconciled.
# Everything else is reported as pending review.
COUNTABLE = f"t.review_status<>'rejected' AND (t.origin<>'extraction' OR t.review_status='verified') AND NOT ({HELD})"


def confirmed(alias="a"):
    """The SQL test for an account the user has confirmed (docs/money.md "New statements wait for you"), for the accounts
    row named `alias`. Derived, not stored, so it can't drift from review history: an account Record created (origin 'record')
    waits until an import reached it, a statement in it was confirmed by the user, or one was reconciled. Undo of a Confirm
    sets the statement back to needs_review, which unconfirms the account again unless something else confirms it."""
    return (f"({alias}.origin<>'record' OR EXISTS(SELECT 1 FROM transaction_imports i WHERE i.account_id={alias}.id) "
            f"OR EXISTS(SELECT 1 FROM statements s WHERE s.account_id={alias}.id AND "
            "(s.review_status='verified' AND s.review_source='user' OR s.reconciliation='reconciled')))")


CONFIRMED = confirmed("a")
# A receipt counts on its own until a card or bank line that is not rejected replaces it: a sale as spending, a
# return (a negative total) as a refund, the same way (docs/money.md "Returns").
STANDALONE_RECEIPT = ("r.review_status='verified' AND r.total_minor<>0 AND r.purchase_date IS NOT NULL AND NOT EXISTS("
                      "SELECT 1 FROM transaction_receipt_links l JOIN transactions lt ON lt.id=l.transaction_id "
                      "WHERE l.receipt_id=r.id AND l.review_status<>'rejected' AND lt.review_status<>'rejected')")
# A verified pay stub counts as net pay on its pay date until the bank deposit that paid it is linked, the same way a
# receipt counts until its charge does (docs/money.md "Money in and paystubs").
# What of a pay stub's net pay no deposit covers (docs/money.md "Money in and paystubs"): its net pay less the deposits linked to it. A
# stub paid into two accounts has one link per deposit, so a part paid into an account that isn't here still counts, and a stub
# whose deposits are all linked counts nothing.
STANDALONE_INCOME_MINOR = ("(i.net_pay_minor-(SELECT coalesce(sum(lt.amount_minor),0) FROM transaction_income_links l JOIN transactions lt "
                           "ON lt.id=l.transaction_id WHERE l.income_record_id=i.id AND l.review_status<>'rejected' AND lt.review_status<>'rejected'))")
STANDALONE_INCOME = f"i.review_status='verified' AND i.net_pay_minor>0 AND i.pay_date IS NOT NULL AND {STANDALONE_INCOME_MINOR}>0"
# A transaction's category: its own (set by the user or a rule), else its matched receipt's; a refund with neither takes
# the category of the purchase it refunds (docs/money.md "Returns").
TRANSACTION_CATEGORY = ("coalesce(t.category,(SELECT r.category FROM transaction_receipt_links l JOIN receipts r ON r.id=l.receipt_id "
                        "WHERE l.transaction_id=t.id AND l.review_status<>'rejected' AND r.category IS NOT NULL ORDER BY l.id LIMIT 1),"
                        "(SELECT coalesce(pt.category,(SELECT pr.category FROM transaction_receipt_links pl JOIN receipts pr ON pr.id=pl.receipt_id "
                        "WHERE pl.transaction_id=pt.id AND pl.review_status<>'rejected' AND pr.category IS NOT NULL ORDER BY pl.id LIMIT 1)) "
                        "FROM transaction_links pk JOIN transactions pt ON pt.id=pk.from_transaction_id WHERE t.transaction_type='refund' "
                        "AND pk.link_type='refund' AND pk.to_transaction_id=t.id AND pk.review_status<>'rejected' ORDER BY pk.id LIMIT 1),'uncategorized')")
# Item categories (finance/splits.py). A charge with a matched, itemised receipt is divided by that receipt's item
# categories, unless the user chose the charge's category themselves; that choice covers the whole charge.
CHARGE_SPLITS = ("s.transaction_id=t.id AND coalesce(t.category_source,'')<>'user' AND s.receipt_id=(SELECT l.receipt_id FROM "
                 "transaction_receipt_links l WHERE l.transaction_id=t.id AND l.review_status<>'rejected' ORDER BY l.id LIMIT 1)")
HAS_SPLITS = f"EXISTS(SELECT 1 FROM category_splits s WHERE {CHARGE_SPLITS})"
# Joined to transactions t: one row per item-category share, or the charge itself when it has none.
TRANSACTION_SPLITS = f"LEFT JOIN category_splits s ON {CHARGE_SPLITS}"
SPLIT_CATEGORY = f"coalesce(s.category,{TRANSACTION_CATEGORY})"
# A receipt shared by a family (record_shares, written by a family delivery) counts only this person's part of it,
# and so does the card charge matched to it: the same fraction of what the card was charged (charge_share below).
RECEIPT_SHARE = "(SELECT x.share_minor FROM record_shares x WHERE x.record_type='receipt' AND x.record_id=r.id)"
RECEIPT_SPENT = f"coalesce({RECEIPT_SHARE},r.total_minor)"
# Worked on magnitudes, then signed, so SQLite (which truncates) and charge_share (which floors) agree on a refund's share.
CHARGE_SHARE = ("(SELECT CASE WHEN -t.amount_minor=x.total_minor THEN x.share_minor ELSE (abs(t.amount_minor*x.share_minor)+abs(x.total_minor)/2)/abs(x.total_minor)"
                "*(CASE WHEN (-t.amount_minor*x.share_minor<0)=(x.total_minor<0) THEN 1 ELSE -1 END) END "
                "FROM transaction_receipt_links l JOIN record_shares x ON x.record_type='receipt' AND x.record_id=l.receipt_id "
                "WHERE l.transaction_id=t.id AND l.review_status<>'rejected' ORDER BY l.id LIMIT 1)")
TRANSACTION_SPENT = f"coalesce({CHARGE_SHARE},-t.amount_minor)"
SPLIT_SPENT = f"coalesce(s.amount_minor,{TRANSACTION_SPENT})"
# Joined to receipts r: one row per item-category share, or the whole receipt under its own category.
RECEIPT_SPLITS = "LEFT JOIN category_splits s ON s.receipt_id=r.id AND s.transaction_id IS NULL"
RECEIPT_SPLIT_CATEGORY = "coalesce(s.category,r.category,'uncategorized')"
RECEIPT_SPLIT_SPENT = f"coalesce(s.amount_minor,{RECEIPT_SPENT})"


def charge_share(charged, share, total):
    """The part of a charge a person carries for a shared receipt: all of their share when the charge is the receipt's
    total, otherwise the same fraction of the charge, its size rounded half up. The same rule as CHARGE_SHARE; a refund's
    amounts are negative."""
    if charged == total:
        return share
    sign = 1 if (charged * share < 0) == (total < 0) else -1
    return sign * ((abs(charged * share) + abs(total) // 2) // abs(total))


def public_receipt(row):
    """Donation review state is private to the dedicated review and answer paths."""
    return {key: row[key] for key in row.keys() if key not in ("tax_revision", "tax_confirmed_revision")}


def receipt_direction(row):
    """'return' for a receipt that gives money back (a negative total), otherwise 'sale'."""
    return "return" if (row["total_minor"] or 0) < 0 else "sale"


def sale_label(total, lines):
    """The tag a receipt shows: Exchange when it has lines both bought and returned, Return when it gives money back,
    otherwise None."""
    lines = [line for line in lines if line]
    if any(line < 0 for line in lines) and any(line > 0 for line in lines):
        return "Exchange"
    return "Return" if (total or 0) < 0 or (lines and all(line < 0 for line in lines)) else None


SALE_LABEL_SQL = ("CASE WHEN EXISTS(SELECT 1 FROM receipt_items i WHERE i.receipt_id=r.id AND i.line_total_minor<0) "
                  "AND EXISTS(SELECT 1 FROM receipt_items i WHERE i.receipt_id=r.id AND i.line_total_minor>0) THEN 'Exchange' "
                  "WHEN r.total_minor<0 THEN 'Return' END")


def in_categories(count):
    """SQL, taking the category list twice, true for a transaction with spending in any of count categories."""
    marks = ",".join("?" * count)
    return (f"(CASE WHEN {HAS_SPLITS} THEN EXISTS(SELECT 1 FROM category_splits s WHERE {CHARGE_SPLITS} AND s.category IN ({marks})) "
            f"ELSE {TRANSACTION_CATEGORY} IN ({marks}) END)")
# Summary columns per record type: one compact "what, when, how much, where from" shape.
# Each query selects id, date, name, amount_minor, currency, review_status, account, document_id.
SUMMARY_QUERIES = {
    "transaction": "SELECT t.id,t.posted_date AS date,coalesce(m.canonical_name,t.description_raw) AS name,t.description_raw AS description,"
                   "t.amount_minor,t.currency,t.transaction_type,t.review_status,a.display_name AS account,t.source_document_id AS document_id "
                   "FROM transactions t JOIN accounts a ON a.id=t.account_id LEFT JOIN merchants m ON m.id=t.merchant_id WHERE t.id IN ({ids})",
    "receipt": "SELECT r.id,r.purchase_date AS date,m.canonical_name AS name,r.total_minor AS amount_minor,r.currency,r.review_status,"
               f"NULL AS account,r.document_id,{SALE_LABEL_SQL} AS sale_label,r.document_kind,r.due_date FROM receipts r "
               "LEFT JOIN merchants m ON m.id=r.merchant_id WHERE r.id IN ({ids})",
    "statement": "SELECT s.id,s.period_end AS date,a.institution AS name,coalesce(s.closing_balance_minor,s.statement_balance_minor) AS amount_minor,"
                 "s.currency,s.review_status,a.display_name AS account,s.document_id FROM statements s JOIN accounts a ON a.id=s.account_id WHERE s.id IN ({ids})",
    "income_record": "SELECT i.id,i.pay_date AS date,m.canonical_name AS name,i.net_pay_minor AS amount_minor,i.currency,i.review_status,"
                     "NULL AS account,i.document_id FROM income_records i LEFT JOIN merchants m ON m.id=i.payer_merchant_id WHERE i.id IN ({ids})",
}
SUMMARY_CHUNK = 500  # Bound on bound parameters per query.
# Fields the user may correct: record type -> field -> (column, kind, label used in validation issues).
CORRECTABLE = {
    "receipt": {"purchase_date": ("purchase_date", "date", "Purchase date"), "merchant": ("merchant_id", "name", "Merchant"),
                **{field: (field + "_minor", "receipt_money", field.capitalize()) for field in ("subtotal", "tax", "tip", "total")},
                # The order-wide discount and the order number (docs/money.md "Order discounts and order numbers").
                "discount": ("discount_minor", "receipt_money", "Discounts"), "order_number": ("order_number", "text", "Order number"),
                "location": ("location", "text", "Location"), "category": ("category", "category", "Category"),
                # sale or return: the signs of the receipt's amounts (docs/money.md "Returns").
                "direction": ("total_minor", "sale_type", "Sale or return"),
                "document_kind": ("document_kind", "document_kind", "Record as"),
                # A bill's own (BILL_FIELDS); its due date is also the date it counts on (purchase_date).
                "issue_date": ("issue_date", "date", "Issue date"), "due_date": ("due_date", "date", "Due date"),
                "period_start": ("period_start", "date", "Period start"), "period_end": ("period_end", "date", "Period end"),
                "amount_due": ("amount_due_minor", "money", "Amount due")},
    "income_record": {"pay_date": ("pay_date", "date", "Pay date"), "payer": ("payer_merchant_id", "name", "Payer or employer"),
                      "period_start": ("period_start", "date", "Period start"), "period_end": ("period_end", "date", "Period end"),
                      "pay_frequency": ("pay_frequency", "pay_frequency", "Pay frequency"),
                      "work_state": ("work_state", "work_state", "Work state"),
                      "gross_pay": ("gross_pay_minor", "money", "Gross pay"), "net_pay": ("net_pay_minor", "money", "Net pay"),
                      "gross_pay_ytd": ("gross_pay_ytd_minor", "money", "Gross pay year to date"),
                      "net_pay_ytd": ("net_pay_ytd_minor", "money", "Net pay year to date"),
                      "taxes": ("taxes_minor", "money", "Taxes this period"),
                      "deductions": ("deductions_minor", "money", "Pre-tax deductions this period")},
    "statement": {"period_start": ("period_start", "date", "Period start"), "period_end": ("period_end", "date", "Period end"),
                  "issue_date": ("issue_date", "date", "Issue date"), "due_date": ("due_date", "date", "Due date"),
                  "opening_balance": ("opening_balance_minor", "money", "Opening balance"),
                  "closing_balance": ("closing_balance_minor", "money", "Closing balance"),
                  "statement_balance": ("statement_balance_minor", "money", "Statement balance"),
                  "minimum_payment": ("minimum_payment_minor", "money", "Minimum payment")},
}
# Which receipt fields a bill shows, and what it calls them: a bill has no tip or store location, and counts its new
# charges (total), not past-due balances (docs/money.md "Bills and their lines").
BILL_FIELDS = ("issue_date", "due_date", "period_start", "period_end", "amount_due")
# A bank statement prints no card balance, minimum payment or due date, and a card statement keeps its previous and new
# balances in its summary, not as an opening and closing balance: neither is offered for correction on the other type.
OTHER_STATEMENT_FIELDS = {"bank": ("statement_balance", "minimum_payment", "due_date"), "credit_card": ("opening_balance", "closing_balance")}
BILL_SHOWN = {"document_kind": "Record as", "merchant": "Provider", "issue_date": "Issue date", "due_date": "Due date", "period_start": "Period start",
              "period_end": "Period end", "total": "New charges", "amount_due": "Amount due", "category": "Category"}
# A bill line's own corrections, kept by printed position like an item's price ("line_kind:3", "member:3"): field -> column.
# A rent bill's line has a rent type ("line_type:3", specs/bill-kinds FR-45), which also sets its mapped line_kind.
LINE_FIELDS = {"line_kind": "line_kind", "line_type": "line_type", "member": "member_id"}
# A receipt item's printed details corrected in its row, kept by printed position like its price ("quantity:3"):
# field -> (column, what its history calls it). The price is its line total (Ledger._correct_item). paid is the item's Paid as you set it,
# a magnitude, or none for worked out (docs/money.md "Item categories and splits").
ITEM_FIELDS = {"description": ("description", "Name of"), "product_code": ("product_code", "Code of"), "quantity": ("quantity", "Quantity of"),
               "unit_price": ("unit_price_minor", "Unit price of"), "tax_code": ("tax_code", "Tax code of"), "paid": ("paid_minor", "Paid for")}
# The ITEM_FIELDS kept as money (decimal text in a correction, minor units in the row).
ITEM_MONEY = ("unit_price", "paid")
TRANSACTION_TYPES = ("purchase", "refund", "payment", "transfer", "deposit", "fee", "interest", "withdrawal", "other")
# A transaction's fields a person may correct when the import or the reading got them wrong (docs/money.md "Corrections"):
# field -> (column, kind). The amount is entered positive, and its direction is a field of its own.
TRANSACTION_CORRECTABLE = {"posted_date": ("posted_date", "date"), "amount": ("amount_minor", "amount"), "direction": ("amount_minor", "direction"),
                           "merchant": ("merchant_id", "name"), "transaction_type": ("transaction_type", "type")}
# What a transaction's fields are called in its history and Correct form; category is set on its own (set_category).
TRANSACTION_LABELS = {"posted_date": "Date", "amount": "Amount", "direction": "Money in or out", "merchant": "Merchant",
                      "transaction_type": "Type", "category": "Category"}
# The review note when a correction clears a record's last issue; with no actor, the history shows it as automatic.
AUTO_VERIFIED_NOTE = "Every automatic check passes after your correction."
UNDO_REASON = "Undid a change"
# A line you added keeps its own chain of corrections on the record, under this prefix and the line's key (docs/money.md "Corrections").
ADDED_LINE = "added_line:"
# What the item dropdown answers (400) while the Category column is hidden (FR-12, docs/money.md "Item categories and splits").
CATEGORY_REFUSED = "Every item on a dining receipt counts as the receipt's category; change it with Edit details."
# Stands in for the tip row's category while the footer looks for that row (FR-27); no real category is spelled like it.
TIP_MARK = "\0tip"
# A bill's line corrections are kept by printed position, so a reading that moves the lines must not move them too (FR-119). The
# reserved key beside a bill's kind entries in receipts.details_json remembers each correction's line amount, which corrections are held
# (not applied: their line prints another amount now) and which held ones were undone. Nothing else reads it.
LINE_CORRECTIONS = "line_corrections"
TAX_FIELDS = {"label": ("code", "Label"), "rate": ("rate_text", "Rate"),
              "taxable": ("taxable_minor", "Taxable amount"), "amount": ("amount_minor", "Amount")}
ADDED_TAX = "added_tax_line:"
TAX_STATE = "tax_line_corrections"
COVERAGE_HELD = "Your choice of which marks each tax line covers wasn't applied:"
# What a held correction's reason calls the field: the history's own word for it.
HELD_WORDS = {"member": "person", "line_kind": "type", "line_type": "type", "price": "price", "description": "name", "product_code": "code",
              "quantity": "quantity", "unit_price": "unit price", "tax_code": "tax code"}
# A receipt's printed details a person may correct, as "detail:<name>" (docs/money.md "Corrections"): name -> (kind, label).
# A tender's amount is "detail:tenders.<n>.amount", n counted from 1.
DETAIL_CORRECTABLE = {"volume": ("decimal_text", "Fuel volume"), "price_per_unit": ("decimal_text", "Fuel price per unit"),
                      "pump_number": ("decimal_text", "Pump number"), "fuel_amount": ("money", "Fuel amount"), "gratuity": ("money", "Gratuity"),
                      "party_size": ("decimal_text", "Party size"), "savings_total": ("money", "Savings total")}
ACCOUNT_HOLDER = "detail:account_holder"  # A bill's account holder, corrected as text of at most 80 characters; cleared means no account holder (FR-139).
TENDER_LABELS = {"gift_card": "Gift card", "ebt": "EBT", "card": "Card", "cash": "Cash", "other": "Payment"}
# What decides a receipt's amount paid after gift cards (refresh_paid): corrections to these fields, or any detail.
PAID_FIELDS = ("total", "direction", "document_kind", "receipt_kind")
# The notes refresh_paid owns: each run removes them all and adds back only the current ones.
PAID_ISSUES = ("Gift card on a return", "Gift card deductions exceed", "Amount paid (")


def unit_price_correction_applies(db, receipt_id, position):
    """Whether a unit-price correction of yours shapes a bill line's rate now (FR-110, FR-119): the latest change to it is neither held (its line prints
    another amount), undone while held, nor an undo back to what the line first printed. The one rule the shown rate and the product check share: an
    applied correction wins, else the exact printed rate wins over rounded cents."""
    changes = db.execute("SELECT id,value,previous,reason FROM record_corrections WHERE record_type='receipt_item' AND record_id=? AND field=? ORDER BY id",
                         (receipt_id, f"unit_price:{position}")).fetchall()
    if not changes:
        return False
    latest = changes[-1]
    row = db.execute("SELECT details_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()
    state = (json.loads(row[0]) if row and row[0] else {}).get(LINE_CORRECTIONS) or {}
    if str(latest["id"]) in (*(state.get("held") or []), *(state.get("undone") or [])):
        return False
    return not (latest["reason"] == UNDO_REASON and latest["value"] == changes[0]["previous"])


def kind_column(row):
    """The column holding a receipts row's kind: bill_kind for a bill, receipt_kind otherwise (specs/bill-kinds P1).
    Its details are details_json[<that kind>]."""
    return "bill_kind" if row["document_kind"] == "bill" else "receipt_kind"


UNITS_SHOWN = {"gallon": "gal", "litre": "L"}


def shown_details(found, currency):
    """Printed details with the text the page shows for each value (the browser does no money formatting): an
    amount's display, or a number's text with its unit ("10.312 gal", "56.00 hrs")."""
    if isinstance(found, list):
        return [shown_details(entry, currency) for entry in found]
    if not isinstance(found, dict):
        return found
    shown = {key: shown_details(entry, currency) for key, entry in found.items()}
    price = shown.get("price_per_unit")
    if isinstance(price, dict) and price.get("unit"):  # A price per gallon or litre: "3.459/gal".
        price["display"] = f"{price['text']}/{UNITS_SHOWN.get(price['unit'], price['unit'])}"
    if "locator" in found and isinstance(found.get("minor"), int):
        shown["display"] = format_minor(found["minor"], currency)
    elif "locator" in found and found.get("text") is not None:
        unit = found.get("unit")
        shown["display"] = f"{found['text']} {UNITS_SHOWN.get(unit, unit)}" if unit else found["text"]
    return shown


def item_table(item, receipt, basis_by_id, currency):
    """What a receipt item's row shows beyond its stored fields (specs/receipt-item-table FR-02, FR-03, FR-05), worked out
    here because the browser does no money work: qty (a weight, the printed quantity, or "1"), unit_price ({display, per} or
    None for "—") and tax_included (the stored share holds part of the receipt's tax). basis_by_id: splits.tax_basis of the
    shared items by id (empty when the receipt isn't divided). Nothing here is stored."""
    details = item.get("details") or {}
    weight = details.get("weight") or {}
    weight = weight if weight.get("display") else {}
    per_weight = details.get("price_per_weight") or {}
    quantity = " ".join((item.get("quantity") or "").split())
    qty = weight["display"] if weight else quantity or "1"
    if weight:
        text = " ".join(str(per_weight.get("text") or "").split())
        if not text:
            unit_price = None  # A weight without a printed price per weight: nothing is calculated.
        else:
            unit = per_weight.get("unit") or weight.get("unit")
            number = (text[1:] if unicodedata.category(text[0]) == "Sc" else text).replace(",", "")
            unit_price = ({"display": f"{number} {currency_code(currency)}", "per": unit} if re.fullmatch(r"\d+(\.\d+)?", number)
                          else {"display": f"{text}/{unit}" if unit else text, "per": None})
    elif item.get("unit_price_minor") is not None:
        unit_price = {"display": format_minor(item["unit_price_minor"], currency), "per": None}
    else:
        try:
            counted = Decimal(quantity) if quantity else None
        except InvalidOperation:
            counted = None
        # Compared, not abs()'d: abs rounds to the context's precision and overflows on a huge exponent.
        if quantity and (counted is None or not counted.is_finite() or counted not in (Decimal(1), Decimal(-1))):
            unit_price = None  # Not exactly one or minus one (a count, a fraction, text): the price of one isn't the line total.
        elif item.get("line_total_minor") is not None:
            unit_price = {"display": format_minor(item["line_total_minor"], currency), "per": None}
        else:
            unit_price = None
    taxed = (bool(receipt["tax_minor"]) and item.get("share_minor") is not None and sum(basis_by_id.values()) != 0
             and basis_by_id.get(item["id"], 0) != 0)
    return {"qty": qty, "unit_price": unit_price, "tax_included": taxed}


def tax_identity(ref):
    label, ordinal = bytes.fromhex(ref).decode().rsplit("#", 1)
    return label, int(ordinal)


def tax_text(name, value, currency):
    if name in ("taxable", "amount") and value is not None:
        return money(value, currency)["decimal"]
    return value


def tax_value(name, text, currency):
    text = (text or "").strip()
    if name == "label":
        if not 1 <= len(text) <= 20:
            raise ValueError("Enter a tax line label of 1 to 20 characters.")
        return splits.printed_code(text)
    if not text:
        return None
    if name == "rate":
        rate = text.removesuffix("%").strip()
        if not re.fullmatch(r"[+]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)", rate) or Decimal(rate) > 100:
            raise ValueError("Enter a tax rate between 0 and 100%.")
        return rate
    minor = to_minor(text, currency)
    if not 0 <= minor <= 2**63 - 1:
        raise ValueError("Enter a non-negative tax amount within range.")
    return minor


def tax_held_prefix(field, value):
    _, ref, name = field.split(":")
    label, ordinal = tax_identity(ref)
    return f"Your change to tax line {label} #{ordinal} ({name}: {value or 'blank'}) wasn't applied:"


def tax_ref(line):
    return line["read_key"] or "added:" + line["added_key"]


def tax_label(db, receipt_id, ref, at=None):
    if ref.startswith("added:"):
        row = db.execute("SELECT value FROM record_corrections WHERE record_type='receipt' AND record_id=? "
                         "AND field=? AND value IS NOT NULL AND (? IS NULL OR id<=?) ORDER BY id DESC LIMIT 1",
                         (receipt_id, ADDED_TAX + ref[6:], at, at)).fetchone()
        return json.loads(row["value"])["code"]
    label, ordinal = tax_identity(ref)
    return f"{label} #{ordinal}" if ordinal > 1 or at is None else label


def shown_added_tax(text, currency):
    if not text:
        return None
    line = json.loads(text)
    return " · ".join(f"{label}: {tax_text(name, line[column], currency)}"
                      for name, (column, label) in TAX_FIELDS.items() if line[column] is not None)


def shown_coverage(text, db, receipt_id, at):
    if not text:
        return None
    choice = json.loads(text)
    parts = []
    for ref, marks in choice.items():
        if ref != "_none":
            label = tax_label(db, receipt_id, ref, at)
            parts.append(f"{label}: {', '.join(marks) or 'none'}")
    parts.extend(f"{mark}: none" for mark in choice["_none"])
    return " · ".join(parts)


def tax_marks(items):
    return sorted({splits.printed_code(item["tax_code"]) for item in items} - {""})


def rate_display(rate_text):
    """A printed tax rate as the page shows it ("7.75000" gives "7.75%", "10.000" gives "10%"), or None when it isn't a number."""
    try:
        rate = Decimal((rate_text or "").strip().rstrip("%").strip())
    except InvalidOperation:
        return None
    return f"{format(rate.normalize(), 'f')}%" if rate.is_finite() else None


def field_labels(record_type, bill=False):
    """What a record type's correctable fields are called (a bill's as BILL_SHOWN names them)."""
    if record_type == "transaction":
        return TRANSACTION_LABELS
    labels = {field: label for field, (_, _, label) in CORRECTABLE.get(record_type, {}).items()}
    return {**labels, **BILL_SHOWN} if bill else labels


def fields_for(record_type, row):
    """The correctable fields of one record: a bill's (BILL_SHOWN), a receipt's without the bill-only ones, or a statement's
    without the other statement type's (OTHER_STATEMENT_FIELDS)."""
    fields = CORRECTABLE.get(record_type, {})
    if record_type == "statement":
        return {field: value for field, value in fields.items() if field not in OTHER_STATEMENT_FIELDS.get(row["statement_type"], ())}
    if record_type != "receipt":
        return fields
    if row["document_kind"] == "bill":
        return {field: (column, kind, BILL_SHOWN[field]) for field, (column, kind, _) in fields.items() if field in BILL_SHOWN}
    return {field: value for field, value in fields.items() if field not in BILL_FIELDS}
PENDING = f"(t.origin='extraction' AND t.review_status IN ('proposed','needs_review') OR t.review_status<>'rejected' AND {HELD})"
# Transactions reconciliation may match: not rejected, and not waiting on their statement.
MATCHABLE = f"t.review_status<>'rejected' AND NOT ({HELD})"

TRANSFER = re.compile(r"\b(TRANSFER|XFER|TRNSFR)\b")
CARD_PAYMENT = re.compile(r"\b(PAYMENT|AUTOPAY|AUTO PAY|AUTOMATIC PAYMENT|PMT|THANK YOU)\b")
REFUND = re.compile(r"\b(REFUND|RETURN|REVERSAL|CREDIT ADJ)\b")
# A receipt line saying money goes back to the customer (docs/money.md "Returns"); a return policy line never does.
RETURN_WORDS = re.compile(r"\b(REFUNDS?|REFUNDED|RETURNS?|RETURNED|REVERSAL|CREDIT ADJ|MERCHANDISE CREDIT|STORE CREDIT|EXCHANGE|CREDIT TO)\b")
RETURN_POLICY = re.compile(r"\b(POLICY|POLICIES|WITHIN|DAYS?|RECEIPT REQUIRED)\b")


def says_return(text):
    """Whether printed text marks a refund or return, not a return policy."""
    text = (text or "").upper()
    return bool(RETURN_WORDS.search(text)) and not RETURN_POLICY.search(text)
STORE_NOISE = re.compile(r"#\s*\d+|\b\d+\b|[^\w\s&]")
LEGAL_SUFFIX = re.compile(r"\b(INC|LLC|LTD|CO|CORP|CORPORATION|COMPANY)\b")


def clean_reason(text):
    """A correction's optional reason: one line of up to 500 characters, or None."""
    text = " ".join((text or "").split())
    if len(text) > 500:
        raise ValueError("Keep the reason under 500 characters.")
    return text or None


def normalize_name(name) -> str:
    """Stable merchant key: case, punctuation, store numbers and legal suffixes removed."""
    text = unicodedata.normalize("NFKC", name or "").upper()
    text = LEGAL_SUFFIX.sub(" ", STORE_NOISE.sub(" ", text))
    return " ".join(text.split())


def category_name(value) -> str:
    """Categories are compared as lower-case words with single spaces."""
    name = " ".join((value or "").split()).lower()
    if not name or len(name) > 60:
        raise ValueError("Enter a category of 1 to 60 characters.")
    if name == "uncategorized":
        raise ValueError("'uncategorized' means no category; choose another name.")
    return name


def name_tokens(name) -> set[str]:
    return {token for token in normalize_name(name).split() if len(token) > 2}


def classify_transaction(description, amount_minor, account_type):
    """Deterministic type from sign, account type and unambiguous keywords; reviewable later."""
    text = normalize_name(description) + " " + (description or "").upper()
    if TRANSFER.search(text):
        return "transfer"
    if CARD_PAYMENT.search(text) and (account_type == "credit_card" and amount_minor > 0 or "CARD" in text or "CRD" in text):
        return "payment"
    if re.search(r"\bINTEREST\b", text):
        return "interest"
    if re.search(r"\bFEE\b", text) and amount_minor < 0:
        return "fee"
    if amount_minor > 0:
        return "refund" if REFUND.search(text) or account_type == "credit_card" else "deposit"
    if re.search(r"\b(ATM|CASH WITHDRAWAL|WITHDRAWAL)\b", text):
        return "withdrawal"
    return "purchase" if amount_minor < 0 else "other"


def fingerprints(account_id, rows):
    """Source-independent identity: equal entries in one source keep distinct ordinals."""
    seen = Counter()
    for row in rows:
        key = (row["posted_date"], row["amount_minor"], row["currency"])
        yield hashlib.sha256(f"v1|{account_id}|{key[0]}|{key[1]}|{key[2]}|{seen[key]}".encode()).hexdigest()
        seen[key] += 1


identities = fingerprints  # insert_transactions has a parameter of the same name.


class AccountNotFound(ValueError):
    """No such account. A ValueError, so callers that don't care answer 400 as before; Delete's routes answer 404."""


class AccountChanged(RuntimeError):
    """Delete was asked with counts the account no longer matches (FR-14). A RuntimeError, so the API answers 409."""


class HouseholdConfig(StrictModel):
    """User-chosen defaults. home_currency reads bare symbols such as $ when nothing contradicts it.
    checkin_weekday is the day of the weekly household check-in: Monday 0 … Sunday 6."""
    home_currency: str | None = None
    checkin_weekday: int = Field(default=6, ge=0, le=6)
    auto_identify_items: bool = True  # Run item identification on each newly recorded receipt.
    filing_status: Literal["single", "married_joint", "head_of_household"] = "single"  # For the pay stub tax estimate.
    birth_year: int | None = Field(default=None, ge=1900, le=2100)  # For required minimum distributions and retirement in the forecast.
    fetch_exchange_rates: bool = True  # Download ECB reference rates for USD totals. Off means no outbound calls for rates.
    fetch_crypto_prices: bool = False  # Fetch crypto market prices (CoinGecko) for coins held. Off means no outbound calls for prices.
    rescan_hours: int = Field(default=6, ge=1, le=168)  # Full rescan of each watched folder, catching changes the watcher missed.
    tax_engine: Literal["engine_1"] = "engine_1"  # The engine slot that works out the year's return (finance/tax_engine.py).
    tax_engine_compare: bool = True  # Also work it out with another engine that can run here (Engine 2), and show where they differ.

    @model_validator(mode="before")
    @classmethod
    def retired_keys(cls, value):
        # ui_v2_screens chose redesigned screens while both UIs shipped; every screen is redesigned now.
        if isinstance(value, dict) and "ui_v2_screens" in value:
            value = {key: item for key, item in value.items() if key != "ui_v2_screens"}
        return value

    @field_validator("tax_engine", mode="before")
    @classmethod
    def engine_slot(cls, value):
        # Engine names saved before the numbered slots: their work is done by Engine 1 now.
        return {"builtin": "engine_1", "opentax": "engine_1"}.get(value, value)

    @field_validator("home_currency")
    @classmethod
    def known(cls, value):
        return currency_code(value) if value else None

    @field_validator("birth_year")
    @classmethod
    def born(cls, value):
        if value is not None and value > date.today().year:
            raise ValueError("Enter the year you were born.")
        return value


STATEMENT_TYPES = (("credit_card",), ("checking", "savings", "other"))


def default_account_name(institution, account_type, last_four):
    """The name an account gets unless one is given: the institution and the type, each word capitalized ("Chase Savings
    1234", "Chase Credit Card 1234"). It leaves out the type when the institution already ends with it ("Household checking",
    not "Household checking checking"); migrations 065, 074 and 078 renamed older rows the same way."""
    kind = account_type.replace("_", " ")
    default = institution if institution.lower() == kind or institution.lower().endswith(" " + kind) else f"{institution} {kind.title()}"
    return f"{default}{' ' + last_four if last_four else ''}"[:160]


# The account type a bank statement's printed type word gives its account (document forms FR-25); other or none: checking.
PRINTED_ACCOUNT_TYPES = {"checking": "checking", "savings": "savings", "money_market": "savings"}


def statement_types(account_type):
    """The account types one statement searches together (publish_statement): a card statement the cards, a bank statement
    checking, savings and other. Any other type only itself."""
    return next((group for group in STATEMENT_TYPES if account_type in group), (account_type,))


class Ledger:
    def __init__(self, store):
        self.store = store

    # Reference data -----------------------------------------------------------

    def merchant(self, db, name):
        key = normalize_name(name)
        if not key:
            return None
        db.execute("INSERT OR IGNORE INTO merchants(canonical_name,normalized_name,created_at,updated_at) VALUES(?,?,?,?)",
                   (" ".join(name.split())[:120], key, now(), now()))
        return db.execute("SELECT id FROM merchants WHERE normalized_name=?", (key,)).fetchone()[0]

    def create_account(self, institution, account_type, currency, display_name=None, last_four=None):
        with self.store.connection() as db:
            return self.account_in(db, institution, account_type, currency, display_name, last_four)

    def account_in(self, db, institution, account_type, currency, display_name=None, last_four=None, origin="user"):
        """Find or create an account inside the caller's transaction. origin says who makes it: 'user' (confirmed at once),
        'record' (a statement Record read: it waits for Confirm) or 'family' (a family delivery). Adding by hand an account
        that waits for Confirm confirms it: an existing 'record' account found with origin 'user' takes that origin."""
        if origin not in ACCOUNT_ORIGINS:
            raise ValueError("Unknown account origin.")
        institution = " ".join((institution or "").split())[:120]
        if not institution:
            raise ValueError("Enter the account's institution.")
        if account_type not in ACCOUNT_TYPES:
            raise ValueError("Choose a supported account type.")
        if last_four is not None and not re.fullmatch(r"\d{4}", last_four):
            raise ValueError("Only the last four digits of an account number may be stored.")
        currency = currency_code(currency)
        existing = self.find_account(db, institution, (account_type,), last_four)
        if existing:
            if existing["currency"] != currency:
                raise ValueError("This account already exists with a different currency.")
            if origin == "user" and existing["origin"] == "record":
                db.execute("UPDATE accounts SET origin='user',updated_at=? WHERE id=?", (now(), existing["id"]))
                existing = dict(db.execute("SELECT * FROM accounts WHERE id=?", (existing["id"],)).fetchone())
            return existing
        cursor = db.execute("INSERT INTO accounts(institution,account_type,display_name,account_last_four,currency,origin,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                            (institution, account_type, display_name[:160] if display_name else default_account_name(institution, account_type, last_four),
                             last_four, currency, origin, now(), now()))
        return dict(db.execute("SELECT * FROM accounts WHERE id=?", (cursor.lastrowid,)).fetchone())

    def retype_account(self, db, account, account_type):
        """A checking account a later statement prints as savings (or the other way): the printed type wins, and a name
        still the default follows it; a name the user gave is kept. No account of that type has the same identity
        (publish_statement looks for one first)."""
        name = account["display_name"]
        if name == default_account_name(account["institution"], account["account_type"], account["account_last_four"]):
            name = default_account_name(account["institution"], account_type, account["account_last_four"])
        db.execute("UPDATE accounts SET account_type=?,display_name=?,updated_at=? WHERE id=?", (account_type, name, now(), account["id"]))
        return dict(db.execute("SELECT * FROM accounts WHERE id=?", (account["id"],)).fetchone())

    def find_account(self, db, institution, account_types, last_four):
        """The institution matches whatever its case: a statement prints "FIRST LOCAL BANK" for the account the user named
        "First Local Bank". An exact match wins. Accounts saved before that may differ only by case; when the institution
        matches several of them and none exactly, none is guessed: ValueError (docs/money.md "New statements wait for you")."""
        institution = " ".join((institution or "").split())[:120]
        rows = db.execute(f"SELECT * FROM accounts WHERE institution=? COLLATE NOCASE AND account_type IN ({','.join('?' * len(account_types))}) "
                          "AND coalesce(account_last_four,'')=? ORDER BY institution=? DESC, id",
                          (institution, *account_types, last_four or "", institution)).fetchall()
        if len(rows) > 1 and rows[0]["institution"] != institution:
            names = ", ".join(f'"{row["display_name"]}"' for row in rows)
            raise ValueError(f'"{institution}" matches {len(rows)} accounts whose institutions differ only in case ({names}), '
                             "so none was chosen. Rename all but one of them on Accounts, then try again.")
        return dict(rows[0]) if rows else None

    def case_twin(self, db, account, institution):
        """Another account a statement could take for this one under `institution`: same institution whatever its case, same
        last four (NULL-aware), and a type the same statement searches (statement_types). Its row, or None."""
        types = statement_types(account["account_type"])
        return db.execute(f"SELECT * FROM accounts WHERE id<>? AND institution=? COLLATE NOCASE AND account_type IN ({','.join('?' * len(types))}) "
                          "AND coalesce(account_last_four,'')=coalesce(?,'') ORDER BY id LIMIT 1",
                          (account["id"], institution, *types, account["account_last_four"])).fetchone()

    def institution_clash(self, db, account):
        """Whether another account has this account's institution in another case where a statement would look for both: the
        clash find_account refuses to guess. Only then may the institution be changed (see rename_account)."""
        return self.case_twin(db, account, account["institution"]) is not None

    def rename_account(self, account_id, institution, display_name):
        """Change an account's name, and its institution only to settle a clash (institution_clash). Statements and family
        sync find an account by its institution, type and last four, so changing it otherwise would make the next Record
        of its statement create a second account. The new institution may not be one a statement would also find another
        account under, whatever its case (docs/money.md "New statements wait for you")."""
        institution, display_name = " ".join((institution or "").split())[:120], " ".join((display_name or "").split())[:160]
        if not institution:
            raise ValueError("Enter the account's institution.")
        if not display_name:
            raise ValueError("Enter a name for the account.")
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            account = self.account(account_id, db)
            if institution != account["institution"]:
                if not self.institution_clash(db, account):
                    raise ValueError("Statements find this account by its institution, so it stays as it is. Only the name can be changed.")
                clash = self.case_twin(db, account, institution)
                if clash:
                    raise ValueError(f'"{clash["display_name"]}" already has this institution and last four. Choose a different institution.')
            db.execute("UPDATE accounts SET institution=?,display_name=?,updated_at=? WHERE id=?", (institution, display_name, now(), account_id))
            return self.account(account_id, db)

    def account(self, account_id, db=None):
        """The account row; on `db` when given, so it is read inside the caller's transaction."""
        if db is None:
            with self.store.connection() as db:
                return self.account(account_id, db)
        row = db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        if row is None:
            raise AccountNotFound("Account not found.")
        return dict(row)

    def accounts(self):
        """The accounts the user has confirmed. One filter here keeps an account that waits for Confirm off every list built from
        it: Accounts, Today, Forecast, the pickers and the assistant's get_accounts (docs/money.md "New statements wait for you")."""
        with self.store.connection() as db:
            return [dict(row) for row in db.execute(f"SELECT a.* FROM accounts a WHERE {CONFIRMED} ORDER BY a.institution, a.account_type, a.account_last_four")]

    def waiting_accounts(self):
        """The accounts that wait for Confirm, each with its newest statement that isn't rejected (the document to open and
        confirm), else None. Kept out of accounts(), so nothing counts them."""
        with self.store.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT a.*,s.id AS statement_id,s.document_id AS statement_document_id FROM accounts a LEFT JOIN statements s ON s.id="
                "(SELECT max(x.id) FROM statements x WHERE x.account_id=a.id AND x.review_status<>'rejected') "
                f"WHERE NOT {CONFIRMED} ORDER BY a.institution, a.account_type, a.account_last_four, a.id")]

    def account_confirmed(self, db, account_id):
        return db.execute(f"SELECT 1 FROM accounts a WHERE a.id=? AND {CONFIRMED}", (account_id,)).fetchone() is not None

    # Evidence -----------------------------------------------------------------

    def add_evidence(self, db, record_type, record_id, source, locator):
        """source: document_id, blob_hash, parse_run_id and a source_key naming the run or import. A reading's link replaces the
        record's links from earlier readings of the same file: each re-read added one more, and the record listed the statement
        once per reading (docs/money.md "Reading a statement or receipt again")."""
        if source["source_key"].startswith("extraction:"):
            db.execute("DELETE FROM financial_evidence_links WHERE record_type=? AND record_id=? AND blob_hash=? AND source_key LIKE 'extraction:%' "
                       "AND source_key<>?", (record_type, record_id, source["blob_hash"], source["source_key"]))
        db.execute("INSERT OR IGNORE INTO financial_evidence_links(record_type,record_id,document_id,blob_hash,parse_run_id,source_key,locator_json,created_at) "
                   "VALUES(?,?,?,?,?,?,?,?)", (record_type, record_id, source["document_id"], source["blob_hash"],
                                               source.get("parse_run_id"), source["source_key"], json.dumps(locator), now()))

    def evidence(self, record_type, record_id):
        with self.store.connection() as db:
            # The file as it is named in the library now: the organized copy of that version once it is filed in a folder (an
            # Unfiled copy's Document__<hash> name says less, and an Inbox copy isn't renamed), else the file as added.
            rows = db.execute("SELECT e.*,coalesce((SELECT m.relative_path FROM managed_files m WHERE m.document_id=e.document_id AND m.blob_hash=e.blob_hash "
                              "AND m.folder NOT IN ('Inbox','Unfiled')),"
                              "o.relative_path) AS relative_path FROM financial_evidence_links e JOIN occurrences o ON o.id=e.document_id "
                              "WHERE e.record_type=? AND e.record_id=? ORDER BY e.id", (record_type, record_id))
            return [{**dict(row), "locator": json.loads(row["locator_json"])} for row in rows]

    # Transactions -------------------------------------------------------------

    def insert_transactions(self, db, account, rows, origin, source, statement_id=None, review_status="proposed", refresh=(), fingerprints=None):
        """Insert or de-duplicate rows, returning (inserted_ids, duplicate_ids). Evidence is always linked.
        A duplicate whose id is in refresh takes this reading's description, dates, type and review state.
        fingerprints: the rows' identities when the caller worked them out over a larger set (a PDF import ticks rows, but
        unticking one must not renumber another); by default they are worked out over `rows`."""
        inserted, duplicates = [], []
        for row, fingerprint in zip(rows, identities(account["id"], rows) if fingerprints is None else fingerprints):
            if row["currency"] != account["currency"]:
                raise ValueError("Transaction currency differs from its account currency; foreign-currency rows need review.")
            kind = row.get("transaction_type") or classify_transaction(row["description"], row["amount_minor"], account["account_type"])
            cursor = db.execute(
                "INSERT OR IGNORE INTO transactions(account_id,statement_id,source_document_id,posted_date,transaction_date,description_raw,"
                "amount_minor,currency,transaction_type,origin,review_status,review_source,source_fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (account["id"], statement_id, source["document_id"], row["posted_date"], row.get("transaction_date"),
                 row["description"][:500], row["amount_minor"], row["currency"], kind, origin, review_status,
                 "automatic" if review_status == "verified" else None, fingerprint, now(), now()))
            if cursor.rowcount:
                record = cursor.lastrowid
                inserted.append(record)
            else:
                record = db.execute("SELECT id FROM transactions WHERE account_id=? AND source_fingerprint=?", (account["id"], fingerprint)).fetchone()[0]
                duplicates.append(record)
                if statement_id:
                    db.execute("UPDATE transactions SET statement_id=coalesce(statement_id,?),updated_at=? WHERE id=?", (statement_id, now(), record))
                if record in refresh:
                    db.execute("UPDATE transactions SET transaction_date=?,description_raw=?,transaction_type=?,review_status=?,review_source=?,updated_at=? WHERE id=?",
                               (row.get("transaction_date"), row["description"][:500], kind, review_status,
                                "automatic" if review_status == "verified" else None, now(), record))
            self.add_evidence(db, "transaction", record, source, row["locator"])
        self.apply_rules(db, inserted)
        from .tax_tags import TaxTags  # Tax rules and suggestions for the new lines (finance/tax_tags.py imports this module).
        TaxTags(self.store).refresh(db, inserted)
        return inserted, duplicates

    def add_manual_transaction(self, account_id, posted_date, description, amount, direction, category=None):
        """A payment entered by hand (docs/money.md): it counts at once, with the person who entered it, and the
        statement or import line for the same payment replaces it when it arrives (reconcile.replace_manual).
        amount: positive text in the account's currency; direction: "out" (money leaves) or "in"."""
        if direction not in ("out", "in"):
            raise ValueError("Choose money out or money in.")
        try:
            day = date.fromisoformat(posted_date).isoformat()
        except (TypeError, ValueError):
            raise ValueError("Enter the date as YYYY-MM-DD.") from None
        text = " ".join((description or "").split())
        if not text or len(text) > 200:
            raise ValueError("Describe the payment in up to 200 characters.")
        with self.store.connection() as db:
            account = db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
            if account is None:
                raise ValueError("Account not found.")
            if not self.account_confirmed(db, account_id):  # The pickers don't offer it; only a crafted request gets here.
                raise ValueError("This account waits for you to confirm its statement.")
            minor = to_minor(amount, account["currency"])
            if minor <= 0:
                raise ValueError("Enter an amount above zero; choose money out or in separately.")
            signed = -minor if direction == "out" else minor
            kind = classify_transaction(text, signed, account["account_type"])
            transaction_id = db.execute(
                "INSERT INTO transactions(account_id,posted_date,description_raw,amount_minor,currency,transaction_type,origin,review_status,review_source,"
                "source_fingerprint,actor,created_at,updated_at) VALUES(?,?,?,?,?,?,'manual','verified','user',?,?,?,?)",
                (account_id, day, text, signed, account["currency"], kind, f"manual:{uuid.uuid4().hex}", actor.current(), now(), now())).lastrowid
            db.execute("UPDATE transactions SET merchant_id=? WHERE id=?", (self.merchant(db, text), transaction_id))
            if category:
                db.execute("UPDATE transactions SET category=?,category_source='user' WHERE id=?", (category_name(category), transaction_id))
            else:
                self.apply_rules(db, [transaction_id])
        return self.record("transaction", transaction_id)

    # Publication of validated extraction ----------------------------------------
    # Each publication is one SQLite transaction. A record the user already verified or
    # rejected is never overwritten by a later extraction; unreviewed ones are replaced.

    def _upsert(self, db, table, source, columns):
        """Write an extraction's record unless the user has decided it; automatic acceptance can be redone.
        A file holding several receipts or pay stubs keeps one per segment (source["segment"], 0 for the first)."""
        segment = source.get("segment", 0) if table in ("receipts", "income_records") else None
        existing = db.execute(f"SELECT id,review_status,review_source FROM {table} WHERE blob_hash=?" + (" AND segment=?" if segment is not None else ""),
                              (source["blob_hash"],) + ((segment,) if segment is not None else ())).fetchone()
        if existing and existing["review_status"] in ("verified", "rejected") and existing["review_source"] == "user":
            return existing["id"], False
        columns = {**columns, "review_source": "automatic" if columns["review_status"] == "verified" else None,
                   "document_id": source["document_id"], "extraction_run_id": source["run_id"], "updated_at": now()}
        if existing:
            db.execute(f"UPDATE {table} SET {','.join(f'{name}=?' for name in columns)} WHERE id=?", (*columns.values(), existing["id"]))
            return existing["id"], True
        columns.update(blob_hash=source["blob_hash"], created_at=now(), **({"segment": segment} if segment is not None else {}))
        cursor = db.execute(f"INSERT INTO {table}({','.join(columns)}) VALUES({','.join('?' * len(columns))})", tuple(columns.values()))
        return cursor.lastrowid, True

    def _published(self, record_type, record_id, written, **extra):
        return {"record_type": record_type, "id": record_id, "status": "published" if written else "kept_reviewed", **extra}

    def publish_receipt(self, record, source, status):
        with self.store.connection() as db:
            # A bill's kind is in bill_kind, a receipt's in receipt_kind (kind_column); the other stays empty.
            column = kind_column({"document_kind": record.get("document_kind", "receipt")})
            kind = record.get(column)
            dining = column == "receipt_kind" and kind == "dining"
            family = column == "receipt_kind" and source["source_key"].startswith("family:")
            before = db.execute(f"SELECT id,{column},total_minor,merchant_id FROM receipts WHERE blob_hash=? AND segment=?", (source["blob_hash"], source.get("segment", 0))).fetchone()
            # What Undo of a receipt's kind change puts back (docs/money.md "Item categories and splits"): taken before this reading changes anything.
            snapshot = self.category_snapshot(db, before["id"]) if source.get("kind_change") and column == "receipt_kind" and before else None
            receipt_id, written = self._upsert(db, "receipts", source, {
                # The kind it was read with and that kind's details, beside any other kind's (docs/documents.md "Receipt kinds").
                # The printed total is written as the total; refresh_paid then counts what was paid after gift cards.
                "receipt_kind": kind if column == "receipt_kind" else None, "bill_kind": kind if column == "bill_kind" else None,
                "details_json": self.merged_details(db, source, kind, record.get("details")), "printed_total_minor": None,
                "pending_details_json": None,
                "merchant_id": self.merchant(db, record["merchant"]) if record["merchant"] else None,
                "purchase_date": record["purchase_date"], "subtotal_minor": record["subtotal_minor"], "tax_minor": record["tax_minor"],
                "tip_minor": record["tip_minor"], "total_minor": record["total_minor"], "currency": record["currency"],
                "discount_minor": record.get("discount_minor"), "order_number": record.get("order_number"),
                "description": record.get("description"), "location": record.get("location"), "category": record.get("category"),
                "recurrence": record.get("recurrence"), "payment_last_four": record.get("payment_last_four"),
                "review_status": status, "validation_json": json.dumps(record["issues"]),
                "return_days_printed": record.get("return_days_printed"), "return_policy_quote": record.get("return_policy_quote"),
                "document_kind": record.get("document_kind", "receipt"), "issue_date": record.get("issue_date"), "due_date": record.get("due_date"),
                "period_start": record.get("period_start"), "period_end": record.get("period_end"),
                "amount_due_minor": record.get("amount_due_minor"), "account_last_four": record.get("account_last_four"),
                "invoice_json": json.dumps(record["invoice"]) if record.get("invoice") else None,
                # Which tax rule this reading set up; None for a record published without one (docs/money.md "Item categories and splits").
                "tax_source": record.get("tax_source"), "read_tax_source": record.get("tax_source"),
                "tax_legend_json": json.dumps(record["tax_legend"]) if record.get("tax_legend") else None,
                # The two printed lines a dining receipt's tip was worked out from; NULL when it is printed or missing (docs/documents.md "Receipt kinds").
                "tip_worked_out_json": json.dumps(record["tip_worked_out"]) if record.get("tip_worked_out") else None,
                # Whether the receipt counts wholly under its category (FR-10); set below for a dining receipt, so a record read as another kind clears it.
                "one_category": 0,
                # 1 when this reading counted the bill's lines' sum because it read no new charges (docs/money.md "Bills and their lines");
                # a publication with no reading (a family's copy) never says so.
                "total_from_lines": 1 if record.get("total_from_lines") and source["run_id"] is not None else 0})
            kept = 0
            if source.get("kind_change") and kind:
                # The user's kind change (docs/documents.md "Receipt kinds"), recorded with the reading it asked for.
                db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,resolved_issues_json,actor,item_categories_json,created_at) "
                           f"VALUES('receipt',?,'{column}',?,?,'[]',?,?,?)", (receipt_id, kind, before[column] if before else None,
                                                                               actor.current(), snapshot, now()))
                if not written:  # Reviewed: amounts, items and review state stay; the kind's details wait for Apply details.
                    db.execute(f"UPDATE receipts SET {column}=?,pending_details_json=?,updated_at=? WHERE id=?",
                               (kind, json.dumps({"kind": kind, "details": record.get("details") or {}, "run_id": source["run_id"], "proposed_at": now()}),
                                now(), receipt_id))
                    if column == "receipt_kind":  # FR-13: the change is yours, so the split follows it now, on a reviewed receipt too.
                        if dining:
                            # D42: the change makes the receipt's category dining, as the reading of a dining receipt does, unless yours stands.
                            if not self.category_corrected(db, receipt_id):
                                db.execute("UPDATE receipts SET category=? WHERE id=?", (splits.DINING, receipt_id))
                            self.apply_one_category(db, receipt_id)
                        else:
                            db.execute("UPDATE receipts SET one_category=0 WHERE id=?", (receipt_id,))
                            self.recategorise_items(db, receipt_id, record["items"], record["merchant"])
                        self.refresh_splits(db, receipt_id)
            if written:
                # Even restoring an identical reading with no items requires a fresh review.
                db.execute("UPDATE receipts SET tax_revision=tax_revision+1,tax_confirmed_revision=NULL WHERE id=?", (receipt_id,))
                self.add_evidence(db, "receipt", receipt_id, source, record["locator"])
                # The lines as stored before this reading, for the line corrections made before FR-119 / FR-170 remembered amounts.
                # (Read lines only: a line you added has no printed amount to guard a correction with.)
                stored = {row[0]: row[1] for row in db.execute("SELECT position,line_total_minor FROM receipt_items WHERE receipt_id=? AND added_key IS NULL", (receipt_id,))}
                kept, found_again, printed = self._replace_items(db, receipt_id, record, source, status, dining, family)
                if kept or found_again:
                    issues = [*record["issues"], *([f"This reading no longer finds {kept} item{'s' if kept > 1 else ''} you worked on; "
                                                    "they were kept at the end of the list. Check them against the receipt."] if kept else []), *found_again]
                    db.execute("UPDATE receipts SET review_status='needs_review',review_source=NULL,validation_json=? WHERE id=?", (json.dumps(issues), receipt_id))
                # After the items: a sale-or-return correction signs them as well as the totals.
                mark_applied = self.apply_corrections(db, "receipt", receipt_id, stored, printed)
                self.add_lines_to_counted_total(db, receipt_id)
                if dining:  # A reading of a dining receipt is one of FR-14's events (docs/money.md "Item categories and splits").
                    self.apply_one_category(db, receipt_id)
                self.refresh_paid(db, receipt_id)
                # The lines are final now. When they differ from what the reading read (lines you added or kept, price corrections, a sale-or-return
                # sign), the stored item-sum warning is worked out for them, not the reading's own; when they are the reading's, its own stands.
                lines = [tuple(row) for row in db.execute("SELECT line_total_minor,discount_minor FROM receipt_items WHERE receipt_id=? ORDER BY position", (receipt_id,))]
                if lines != [(item["line_total_minor"], item.get("discount_minor")) for item in record["items"]]:
                    self.refresh_item_sum(db, receipt_id)
                # A reading that changed the counted total removes the charge links it no longer supports (FR-28; docs/money.md
                # "Reading a statement or receipt again"). A bill's payment links, a pay stub's deposit links and Correct… on a total are unchanged.
                now_row = db.execute("SELECT total_minor,document_kind FROM receipts WHERE id=?", (receipt_id,)).fetchone()
                if before and now_row["document_kind"] != "bill" and now_row["total_minor"] != before["total_minor"]:
                    from .reconcile import Reconciler  # reconcile.py imports this module.
                    Reconciler(self.store).drop_stale_links(db, receipt_id, {"total_minor": before["total_minor"], "merchant_id": before["merchant_id"]})
                db.execute("DELETE FROM receipt_rewards WHERE receipt_id=?", (receipt_id,))
                db.executemany("INSERT INTO receipt_rewards(receipt_id,position,kind,description,amount_text,expires_on,link,locator_json,created_at,updated_at) "
                               "VALUES(?,?,?,?,?,?,?,?,?,?)",
                               [(receipt_id, position, reward["kind"], reward["description"], reward["amount"], reward["expires"], reward["link"],
                                 json.dumps(reward["locator"]), now(), now()) for position, reward in enumerate(record.get("rewards", []), 1)])
                db.execute("DELETE FROM receipt_tax_lines WHERE receipt_id=?", (receipt_id,))
                ordinals = Counter()
                for position, line in enumerate(record.get("tax_lines", []), 1):
                    code = line["code"]
                    ordinals[code] += 1
                    ref = f"{code}#{ordinals[code]}".encode().hex()
                    baseline = {name: line.get(name) for name in ("code", "rate_text", "taxable_minor", "amount_minor")}
                    # resolve_coverage restores this baseline into covers_json before splitting.
                    reading = {**baseline, "covers": line["covers"]} if family and line.get("covers") is not None else baseline
                    db.execute("INSERT INTO receipt_tax_lines(receipt_id,position,code,rate_text,taxable_minor,amount_minor,locator_json,read_key,read_json,created_at,updated_at) "
                               "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                               (receipt_id, position, *baseline.values(), json.dumps(line["locator"]), ref, json.dumps(reading), now(), now()))
                # Only now do the marks meet this reading's lines. Preserve untouched readings' flags.
                coverage = self.apply_tax_evidence(db, receipt_id)
                if coverage or mark_applied or db.execute("SELECT 1 FROM receipt_items WHERE receipt_id=? AND added_key IS NOT NULL AND tax_code IS NOT NULL",
                                              (receipt_id,)).fetchone():
                    self.refresh_taxed(db, receipt_id)
                self.refresh_splits(db, receipt_id)
        return self._published("receipt", receipt_id, written, items=len(record["items"]), kept=kept)

    @staticmethod
    def merged_details(db, source, kind, details):
        """A receipt's details by kind: this reading replaces only the entry for the kind it read, so an earlier kind's
        details come back with an undo of a kind change. None for a record not read with kinds (a bill read before bill kinds).
        kind is the receipt kind or, for a bill, the bill kind (kind_column)."""
        row = db.execute("SELECT details_json FROM receipts WHERE blob_hash=? AND segment=?", (source["blob_hash"], source.get("segment", 0))).fetchone()
        found = json.loads(row["details_json"]) if row and row["details_json"] else {}
        if kind is None:  # A bill's held line corrections outlive a reading without a kind (FR-119).
            kept = {key: found[key] for key in (LINE_CORRECTIONS, TAX_STATE) if key in found}
            return json.dumps(kept) if kept else None
        return json.dumps({**found, kind: details or {}})

    def chosen_kind(self, blob_hash, segment, field="receipt_kind"):
        """The kind the user last chose for the receipt or bill at this file part, or None (none chosen, or undone back
        to none). field: the kind correction that fits the reading, receipt_kind or bill_kind (kind_column)."""
        if field not in ("receipt_kind", "bill_kind"):
            raise ValueError("Unknown kind field.")
        with self.store.connection() as db:
            row = db.execute("SELECT c.value FROM record_corrections c JOIN receipts r ON r.id=c.record_id WHERE c.record_type='receipt' "
                             "AND c.field=? AND r.blob_hash=? AND r.segment=? ORDER BY c.id DESC LIMIT 1", (field, blob_hash, segment)).fetchone()
        return row[0] if row and row[0] else None

    def remembered_kind(self, merchant):
        """The receipt kind of this merchant's receipts you settled (reviewed and confirmed, or changed the kind of), or None
        when there are none or they don't all agree (docs/documents.md "Receipt kinds")."""
        key = normalize_name(merchant)
        if not key:
            return None
        with self.store.connection() as db:
            kinds = {row[0] for row in db.execute(
                "SELECT r.receipt_kind FROM receipts r JOIN merchants m ON m.id=r.merchant_id WHERE m.normalized_name=? AND r.document_kind='receipt' "
                "AND r.receipt_kind IS NOT NULL AND ((r.review_status='verified' AND r.review_source='user') OR EXISTS (SELECT 1 FROM record_corrections c "
                "WHERE c.record_type='receipt' AND c.record_id=r.id AND c.field='receipt_kind')) ORDER BY r.id DESC LIMIT 20", (key,))}
        return kinds.pop() if len(kinds) == 1 else None

    def apply_details(self, receipt_id):
        """Apply details (FR-12): the details read for a reviewed receipt's new kind become current, as a correction with
        Undo. Amounts and the review state don't change, even with a gift card (decision D-P4)."""
        with self.store.connection() as db:
            row = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
            if row is None:
                raise ValueError("Financial record not found.")
            pending = json.loads(row["pending_details_json"] or "null")
            if not pending:
                raise ValueError("There are no details waiting to be applied.")
            everything = json.loads(row["details_json"] or "{}")
            previous = everything.get(pending["kind"])
            everything[pending["kind"]] = pending["details"]
            db.execute("UPDATE receipts SET details_json=?,pending_details_json=NULL,updated_at=? WHERE id=?", (json.dumps(everything), now(), receipt_id))
            correction = db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,resolved_issues_json,actor,created_at) "
                                    "VALUES('receipt',?,'receipt_details',?,?,'[]',?,?)",
                                    (receipt_id, pending["kind"], json.dumps(previous) if previous is not None else None, actor.current(), now())).lastrowid
        return {**self.record("receipt", receipt_id), "correction_ids": [correction]}

    def _undo_kind(self, db, receipt_id, row):
        """Undo a kind change or an Apply details (undo_corrections). A kind change puts the earlier kind back, so its
        details are current again, and drops any proposal for the undone kind; undoing Apply details puts them back to
        wait. Each is recorded, so later readings see the undone choice. A bill put back to a kind other than rent loses
        its lines' rent types; each line keeps its line_kind (specs/bill-kinds FR-42)."""
        receipt = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        if row["field"] in ("receipt_kind", "bill_kind"):
            column = row["field"]
            # The Undo is a correction too, holding the state just before it, so undoing the Undo is exact.
            db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,resolved_issues_json,reason,actor,item_categories_json,created_at) "
                       f"VALUES('receipt',?,'{column}',?,?,'[]',?,?,?,?)", (receipt_id, row["previous"], row["value"], UNDO_REASON, actor.current(),
                                                                          self.category_snapshot(db, receipt_id) if column == "receipt_kind" else None, now()))
            db.execute(f"UPDATE receipts SET {column}=?,pending_details_json=NULL,updated_at=? WHERE id=?", (row["previous"], now(), receipt_id))
            if column == "bill_kind" and row["previous"] != "rent":
                db.execute("UPDATE receipt_items SET line_type=NULL,updated_at=? WHERE receipt_id=? AND line_type IS NOT NULL", (now(), receipt_id))
            if column == "receipt_kind":
                self._undo_categories(db, receipt_id, row)
                self.refresh_splits(db, receipt_id)
            return
        if row["value"] is None:
            raise ValueError("Those details were already put back to wait; apply them again instead.")
        everything = json.loads(receipt["details_json"] or "{}")
        applied = everything.get(row["value"])
        if row["previous"] is None:
            everything.pop(row["value"], None)
        else:
            everything[row["value"]] = json.loads(row["previous"])
        pending = {"kind": row["value"], "details": applied or {}, "run_id": None, "proposed_at": now()}
        db.execute("UPDATE receipts SET details_json=?,pending_details_json=?,updated_at=? WHERE id=?",
                   (json.dumps(everything), json.dumps(pending), now(), receipt_id))
        db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,resolved_issues_json,reason,actor,created_at) "
                   "VALUES('receipt',?,'receipt_details',NULL,?,'[]',?,?,?)", (receipt_id, row["value"], UNDO_REASON, actor.current(), now()))

    @staticmethod
    def current_details(row):
        """A receipt's or bill's details for the kind it is read as now ({} when it has none)."""
        kind = row[kind_column(row)]
        if not row["details_json"] or not kind:
            return {}
        return json.loads(row["details_json"]).get(kind) or {}

    def refresh_paid(self, db, receipt_id):
        """What a receipt counts after gift cards (docs/money.md "Gift cards"; spec D15): the printed total less its gift-card
        tenders, kept in total_minor, with the printed total in printed_total_minor as a magnitude. Idempotent; it never
        sets a receipt verified. Rules, first match: a gift card on a return isn't handled (the signed printed total counts,
        with a note); deductions above the total count the printed total, with a note; a gift card counts the amount paid;
        otherwise the printed total counts as today. A linked charge that no longer equals the amount paid gets a note."""
        row = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        if row is None:
            return
        stored = json.loads(row["validation_json"])
        issues = [issue for issue in stored if not issue.startswith(PAID_ISSUES)]
        printed = row["printed_total_minor"] if row["printed_total_minor"] is not None else (abs(row["total_minor"]) if row["total_minor"] is not None else None)
        gift = sum(abs(tender["minor"]) for tender in self.current_details(row).get("tenders", [])
                   if tender.get("tender_type") == "gift_card" and tender.get("minor") is not None)
        sign = -1 if self.effective_receipt_direction(db, row) == "return" else 1
        total, kept = row["total_minor"], None
        if row["document_kind"] == "bill" or printed is None or (not gift and row["printed_total_minor"] is None):
            if row["document_kind"] == "bill" and row["printed_total_minor"] is not None:  # Recorded as a bill: it counts its total once more.
                total = sign * printed
        elif gift and sign == -1:
            total = -printed
            issues.append("Gift card on a return isn't handled; check the amount.")
        elif gift > printed:
            total = printed
            issues.append("Gift card deductions exceed the total; the printed total is counted until you correct it.")
        elif gift:
            total, kept = document_checks.amount_paid(printed, [gift], None, row["currency"])[0], printed
            charged = db.execute("SELECT -t.amount_minor FROM transaction_receipt_links l JOIN transactions t ON t.id=l.transaction_id WHERE l.receipt_id=? "
                                 "AND l.review_status<>'rejected' AND t.review_status<>'rejected' ORDER BY l.id LIMIT 1", (receipt_id,)).fetchone()
            if charged and charged[0] != total:
                issues.append(f"Amount paid ({money(total, row['currency'])['decimal']}) no longer equals the linked charge "
                              f"({money(charged[0], row['currency'])['decimal']}).")
        else:
            total = sign * printed
        added = [issue for issue in issues if issue.startswith(PAID_ISSUES) and issue not in stored]
        review = ("needs_review", None) if added and row["review_source"] != "user" else (row["review_status"], row["review_source"])
        db.execute("UPDATE receipts SET total_minor=?,printed_total_minor=?,validation_json=?,review_status=?,review_source=?,updated_at=? WHERE id=?",
                   (total, kept, json.dumps(issues), *review, now(), receipt_id))
        if total != row["total_minor"]:
            self.refresh_splits(db, receipt_id)

    def detail_fields(self, row):
        """A receipt's current details a person may correct: {"detail:<path>": (kind, label)}."""
        if row["document_kind"] == "bill":  # A kinded bill that is not an invoice has an account holder to correct, printed or not (FR-139).
            return {ACCOUNT_HOLDER: ("detail_text", "Account holder")} if row["bill_kind"] and not row["invoice_json"] else {}
        details = self.current_details(row)
        fields = {f"detail:{name}": entry for name, entry in DETAIL_CORRECTABLE.items() if name in details}
        tenders = details.get("tenders", [])
        for number, tender in enumerate(tenders, 1):
            label = TENDER_LABELS.get(tender.get("tender_type"), "Payment")
            same = [entry for entry in tenders if entry.get("tender_type") == tender.get("tender_type")]
            fields[f"detail:tenders.{number}.amount"] = ("money", f"{label} amount" + (f" {same.index(tender) + 1}" if len(same) > 1 else ""))
        return fields

    @staticmethod
    def detail_entry(details, field):
        """(the dict holding a detail's value, value key) for "detail:<name>" or "detail:tenders.<n>.amount"; None when
        the current details don't have it."""
        parts = field.removeprefix("detail:").split(".")
        if len(parts) == 1 and isinstance(details.get(parts[0]), dict):
            return details[parts[0]], "minor" if DETAIL_CORRECTABLE.get(parts[0], ("",))[0] == "money" else "text"
        if len(parts) == 3 and parts[0] == "tenders" and parts[1].isdigit() and parts[2] == "amount":
            tenders = details.get("tenders", [])
            if 1 <= int(parts[1]) <= len(tenders):
                return tenders[int(parts[1]) - 1], "minor"
        return None

    def _set_detail(self, db, receipt_id, field, text, currency):
        """Write one corrected detail into the receipt's current details; returns its text before. A detail the reading
        no longer has is refused."""
        row = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        details = self.current_details(row)
        if field == ACCOUNT_HOLDER:
            return self._set_account_holder(db, row, details, text)
        found = self.detail_entry(details, field)
        if found is None:
            raise ValueError("This detail is no longer in the reading.")
        entry, key = found
        previous = (money(abs(entry[key]), currency)["decimal"] if entry.get(key) is not None else None) if key == "minor" else entry.get("text")
        if key == "minor":
            amount = abs(to_minor(text, currency)) if text is not None else None
            entry["minor"] = -amount if amount is not None and field == "detail:savings_total" else amount  # Savings are money off.
        else:
            if text is not None:
                try:
                    if not Decimal(str(text).strip().replace(",", "")).is_finite():
                        raise InvalidOperation
                except InvalidOperation:
                    raise ValueError("Enter a number as printed, such as 10.312.") from None
            entry["text"] = str(text).strip() if text is not None else None
        entry["status"] = "proposed" if entry.get(key) is not None else "missing"
        everything = json.loads(row["details_json"])
        everything[row[kind_column(row)]] = details
        db.execute("UPDATE receipts SET details_json=?,updated_at=? WHERE id=?", (json.dumps(everything), now(), receipt_id))
        return previous

    def _set_account_holder(self, db, row, details, text):
        """Write a bill's corrected account holder into its details; returns its text before. A bill that printed none gets the entry, with no source line;
        one the reading printed keeps its source line, so Find still shows what the bill says."""
        text = " ".join(str(text).split()) if text is not None else None
        if text is not None and (len(text) > 80 or not re.search(r"[^\W\d_]", text)):
            raise ValueError("Enter the account holder's name, up to 80 characters.")
        entry = details.setdefault("account_holder", {"text": None, "locator": {"line_ids": [], "quotes": []}})
        previous, entry["text"] = entry.get("text"), text
        entry["status"] = "proposed" if text else "missing"
        everything = json.loads(row["details_json"])
        everything[row[kind_column(row)]] = details
        db.execute("UPDATE receipts SET details_json=?,updated_at=? WHERE id=?", (json.dumps(everything), now(), row["id"]))
        return previous

    def retire_segments(self, blob_hash, keep, note=None):
        """Receipts, bills and pay stubs of a file's segments that its latest reading no longer finds (keep: the segments it found;
        none when the file became a later page of a combined document). One the user never decided stops counting (rejected
        automatically, so a later reading that finds it again restores it); one the user decided keeps their decision with a note.
        The note names a bill a "bill" (FR-132)."""
        retired = 0
        with self.store.connection() as db:
            marks = ",".join("?" * len(keep))
            for table, noun in (("receipts", "receipt"), ("income_records", "pay stub")):
                kind = ", document_kind" if table == "receipts" else ", 'receipt' AS document_kind"
                for row in db.execute(f"SELECT id,review_source,validation_json{kind} FROM {table} WHERE blob_hash=?" + (f" AND segment NOT IN ({marks})" if keep else ""),
                                      (blob_hash, *keep)).fetchall():
                    text = note or f"The latest reading of this file no longer finds this {'bill' if row['document_kind'] == 'bill' else noun}; check how the file was split."
                    issues = [issue for issue in json.loads(row["validation_json"]) if issue != text] + [text]
                    if row["review_source"] == "user":
                        db.execute(f"UPDATE {table} SET validation_json=?,updated_at=? WHERE id=?", (json.dumps(issues), now(), row["id"]))
                    else:
                        db.execute(f"UPDATE {table} SET review_status='rejected',review_source='automatic',validation_json=?,updated_at=? WHERE id=?",
                                   (json.dumps(issues), now(), row["id"]))
                        if table == "receipts":
                            self.refresh_splits(db, row["id"])
                    retired += 1
        return retired

    @staticmethod
    def item_keys(items):
        """Reading-independent identity of receipt lines: description and line total, with an ordinal for repeated lines."""
        seen = Counter()
        for item in items:
            key = (normalize_name(item["description"]), item["line_total_minor"])
            yield (*key, seen[key])
            seen[key] += 1

    def _replace_items(self, db, receipt_id, record, source, status, dining, family):
        """Write this reading's items. An item it finds again keeps its id, so its identification, write-off tags, household
        lot and the user's category stay; it takes the new text and position. One it no longer finds is removed, unless the
        user worked on it: then it is kept after the new items. Returns how many were kept that way. dining: the item
        category memory isn't read (docs/money.md "Item categories and splits": a dining receipt counts as one category).
        A line you added is never matched, replaced or dropped: it follows the others in the order added, with its lots (docs/money.md
        "Reading a statement or receipt again"). Returns (how many were kept, a note for each added line this reading now also finds, and `printed`:
        the amount each line this reading wrote prints, by the position it lands at, taken from the reading's own items before any correction,
        retention or sign is applied; a kept or added line has none, it printed nothing in this reading, FR-170)."""
        earlier = [dict(row) for row in db.execute("SELECT * FROM receipt_items WHERE receipt_id=? AND added_key IS NULL ORDER BY position", (receipt_id,))]
        added = [dict(row) for row in db.execute("SELECT * FROM receipt_items WHERE receipt_id=? AND added_key IS NOT NULL ORDER BY position", (receipt_id,))]
        removed = {(row["description_key"], row["ordinal"]) for row in db.execute(
            "SELECT description_key,ordinal FROM deleted_receipt_items WHERE receipt_id=?", (receipt_id,))}
        seen_descriptions = Counter()
        incoming = []
        for position, item in enumerate(record["items"], 1):
            key = normalize_name(item["description"])
            ordinal = seen_descriptions[key]
            seen_descriptions[key] += 1
            if (key, ordinal) not in removed:
                incoming.append((position, item))
        by_key = dict(zip(self.item_keys(earlier), earlier))
        matched = {}  # new position -> earlier item
        for (position, _), key in zip(incoming, self.item_keys([item for _, item in incoming])):
            if key in by_key:
                matched[position] = by_key.pop(key)
        found_again = self.added_lines_found_again(added, [item for position, item in incoming if position not in matched], "line_total_minor",
                                                   record["currency"])
        kept = [item for item in by_key.values() if self.item_worked_on(db, receipt_id, item)]
        self.carry_basis(db, receipt_id, earlier, kept)
        for item in by_key.values():
            if item not in kept:
                db.execute("DELETE FROM financial_evidence_links WHERE record_type='receipt_item' AND record_id=?", (item["id"],))
                db.execute("DELETE FROM receipt_items WHERE id=?", (item["id"],))
        # Lines and their lots move to their new positions in two steps, as positions are unique per receipt.
        moves = {**{item["position"]: position for position, item in matched.items()},
                 **{item["position"]: len(record["items"]) + index for index, item in enumerate(kept, 1)},
                 **{item["position"]: len(record["items"]) + len(kept) + index for index, item in enumerate(added, 1)}}
        for table in ("receipt_items", "inventory_lots"):
            db.execute(f"UPDATE {table} SET position=-position WHERE receipt_id=? AND position>0", (receipt_id,))
            db.executemany(f"UPDATE {table} SET position=? WHERE receipt_id=? AND position=?", [(new, receipt_id, -old) for old, new in moves.items()])
        # A lot whose line had already gone (a reading before this change replaced every line) keeps its product, not a position.
        db.execute("UPDATE inventory_lots SET position=NULL WHERE receipt_id=? AND position<0", (receipt_id,))
        remembered = {} if dining else self.remembered_categories(db, record["merchant"])
        for position, item in incoming:
            category, category_source = remembered.get(normalize_name(item["description"])), "memory"
            if category is None:
                category, category_source = receipt_category(item.get("category")), "model"
            taxed = None if item.get("taxed") is None else int(item["taxed"])
            values = (item["description"], item.get("product_code"), item.get("quantity"), item.get("unit_price_minor"), item["line_total_minor"],
                      item.get("discount_minor"), taxed, taxed, item.get("line_holder"), item.get("line_kind"), item.get("line_type"),
                      json.dumps(item["details"]) if item.get("details") else None, item.get("tax_code"))
            paid = item.get("paid_minor") if family else None
            # Whose line it is: as the family sent it, else the person's own choice from before, else nobody yet.
            member, member_source = item.get("member_id"), item.get("member_source") or ("configured" if item.get("member_id") else None)
            if position in matched:
                item_id, earlier_item = matched[position]["id"], matched[position]
                if earlier_item["category_source"] == "user":  # The user's own category outlives any reading.
                    category, category_source = earlier_item["category"], "user"
                if member is None and earlier_item["member_source"] == "user":
                    member, member_source = earlier_item["member_id"], "user"
                # paid_minor goes with the reading's other values: a Paid you set is kept by printed position and re-applied (apply_corrections).
                db.execute("UPDATE receipt_items SET description=?,product_code=?,quantity=?,unit_price_minor=?,line_total_minor=?,discount_minor=?,taxed=?,read_taxed=?,"
                           "line_holder=?,line_kind=?,line_type=?,details_json=?,tax_code=?,category=?,category_source=?,member_id=?,member_source=?,review_status=?,"
                           "paid_minor=?,updated_at=? WHERE id=?",
                           (*values, category, category_source if category else None, member, member_source, status, paid, now(), item_id))
                db.execute("DELETE FROM financial_evidence_links WHERE record_type='receipt_item' AND record_id=?", (item_id,))
            else:
                item_id = db.execute("INSERT INTO receipt_items(receipt_id,position,description,product_code,quantity,unit_price_minor,line_total_minor,discount_minor,"
                                     "taxed,read_taxed,line_holder,line_kind,line_type,details_json,tax_code,category,category_source,member_id,member_source,review_status,"
                                     "paid_minor,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                     (receipt_id, position, *values, category, category_source if category else None, member, member_source,
                                      status, paid, now(), now())).lastrowid
            self.add_evidence(db, "receipt_item", item_id, source, item["locator"])
        return len(kept), found_again, {position: item["line_total_minor"] for position, item in incoming}

    def carry_basis(self, db, receipt_id, earlier, kept):
        """What a line kept for your work last printed (FR-170): for each kept line, `[its description, the amount it last printed, its ordinal among
        lines of that description and amount]`, kept by item id in `line_corrections.basis`. The amount is the one a real reading printed at the line's
        position in the reading before this one (`read`), or the basis the line already carried when that reading kept it too; never a stored amount,
        which may hold your correction. A line with no such amount (a record from before `read`, or one no reading printed) has none. The ordinal
        counts, as `printed_item` does on the guard side, the earlier positions that reading printed with the same description and the same printed
        amount, never a stored amount (CR7-1)."""
        state = self.line_state(db, receipt_id)
        read = state["read"] or {}
        names = {item["position"]: normalize_name(item["description"]) for item in earlier if str(item["position"]) in read}
        basis = {}
        for item in kept if state["read"] is not None else ():
            carried = state["basis"].get(str(item["id"]))
            if carried is None and str(item["position"]) in read:
                amount, name = read[str(item["position"])], names[item["position"]]
                ordinal = sum(1 for position, other in names.items() if position < item["position"] and other == name and read[str(position)] == amount)
                carried = [name, amount, ordinal]
            if carried is not None:
                basis[str(item["id"])] = carried
        if basis != state["basis"]:
            state["basis"] = basis
            self.save_line_state(db, receipt_id, state)

    @staticmethod
    def added_lines_found_again(added, found, column, currency, groups=False):
        """A note for each line you added whose amount a line this reading newly finds also has (docs/money.md "Reading a statement or receipt
        again"): you typed the line, so its words rarely equal the printed ones, and the amount is what says it may be the same line. found: the
        lines the reading before didn't find (a pay stub's: of the same group); column: the amount to compare (a pay line's is this period)."""
        notes = []
        for mine in added:
            amount = mine[column]
            same = next((line for line in found if amount is not None and line[column] is not None and abs(line[column]) == abs(amount)
                         and (not groups or line["line_group"] == mine["line_group"])), None)
            if same is not None:
                notes.append(f"This reading now finds {same['description']} ({format_minor(abs(amount), currency)}), the same amount as "
                             f"{mine['description']}, a line you added. If it's the same line, remove yours.")
        return notes

    def delete_item(self, receipt_id, position):
        """Remove one line and its dependent item data, remembering it across later readings."""
        with self.store.transaction(), self.store.connection() as db:  # The write lock first: a line you added is read, checked and written as one step.
            item = db.execute("SELECT i.* FROM receipt_items i JOIN receipts r ON r.id=i.receipt_id "
                              "WHERE i.receipt_id=? AND i.position=? AND r.review_status<>'rejected'", (receipt_id, position)).fetchone()
            if item is None:
                raise ValueError("Receipt item not found.")
            if item["added_key"] is not None:  # A line you added is removed through its own chain, not remembered by description (docs/money.md "Corrections").
                self._remove_added_item(db, db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone(), item, None)
            else:
                key = normalize_name(item["description"])
                # Match by normalized description, including earlier removals, so repeated lines keep distinct ordinals.
                before = sum(normalize_name(row[0]) == key for row in db.execute(
                    "SELECT description FROM receipt_items WHERE receipt_id=? AND position<? AND added_key IS NULL", (receipt_id, position)))
                before += db.execute("SELECT count(*) FROM deleted_receipt_items WHERE receipt_id=? AND position<? AND description_key=?",
                                     (receipt_id, position, key)).fetchone()[0]
                db.execute("INSERT INTO deleted_receipt_items(receipt_id,position,description,description_key,ordinal,actor,created_at) "
                           "VALUES(?,?,?,?,?,?,?)", (receipt_id, position, item["description"], key, before, actor.current(), now()))
                fields = [f"{name}:{position}" for name in ("price", *LINE_FIELDS, *ITEM_FIELDS)]
                db.execute(f"DELETE FROM record_corrections WHERE record_type='receipt_item' AND record_id=? AND field IN ({','.join('?' * len(fields))})",
                           (receipt_id, *fields))
                db.execute("DELETE FROM financial_evidence_links WHERE record_type='receipt_item' AND record_id=?", (item["id"],))
                # Keep a product already added to the household, but detach it from this removed line.
                db.execute("UPDATE inventory_lots SET position=NULL,updated_at=? WHERE receipt_id=? AND position=?", (now(), receipt_id, position))
                db.execute("DELETE FROM receipt_items WHERE id=?", (item["id"],))
                self.refresh_splits(db, receipt_id)
                self.refresh_item_sum(db, receipt_id)
        return self.record("receipt", receipt_id)  # After the commit, so the answer is the stored state.

    @staticmethod
    def item_worked_on(db, receipt_id, item):
        """Whether the user categorised, identified or tagged a receipt line, said whose it is, or keeps it in the household (a lot)."""
        return item["category_source"] == "user" or item.get("member_source") == "user" or db.execute(
            "SELECT EXISTS(SELECT 1 FROM item_resolutions WHERE receipt_item_id=:i AND review_status='verified') "
            "OR EXISTS(SELECT 1 FROM tax_tags WHERE receipt_item_id=:i AND (source='user' OR review_status='verified')) "
            "OR EXISTS(SELECT 1 FROM inventory_lots WHERE receipt_id=:r AND position=:p)",
            {"i": item["id"], "r": receipt_id, "p": item["position"]}).fetchone()[0] == 1

    # Item categories --------------------------------------------------------------
    # Each receipt item has its own spending category; category_splits divides the money (finance/splits.py).

    @staticmethod
    def remembered_categories(db, merchant):
        """{item key: category} the user chose before for items from this seller."""
        return dict(db.execute("SELECT item_key,category FROM item_category_memory WHERE merchant_key=?", (normalize_name(merchant),)).fetchall())

    @staticmethod
    def category_snapshot(db, receipt_id):
        """The state a kind change (or its Undo) is about to leave, as JSON for record_corrections.item_categories_json: whether FR-10 had
        applied, the receipt's own category (the reading that follows rewrites it) and each item's category and where it came from."""
        flag, category = db.execute("SELECT one_category,category FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        return json.dumps({"one_category": flag, "category": category,
                           "items": [[item["id"], item["category"], item["category_source"]] for item in db.execute(
                               "SELECT id,category,category_source FROM receipt_items WHERE receipt_id=? ORDER BY position", (receipt_id,))]})

    def _undo_categories(self, db, receipt_id, row):
        """Undo of a receipt kind change, for the categories (FR-13). With the snapshot taken when the kind changed: the flag and each item
        still there get back what they held, and nothing else is applied. A correction from before the snapshots has none: the kind put back
        applies FR-10 (dining), or gives the items their categories as a reading would (any other kind), from the latest reading."""
        if row["item_categories_json"]:
            snapshot = json.loads(row["item_categories_json"])
            db.execute("UPDATE receipts SET one_category=? WHERE id=?", (snapshot["one_category"], receipt_id))
            # The kind's reading rewrote the receipt's category: it goes back too, unless you corrected it since (a snapshot from before this
            # key was kept leaves it as it is).
            if "category" in snapshot and not db.execute("SELECT 1 FROM record_corrections WHERE record_type='receipt' AND record_id=? AND field='category' AND id>?",
                                                         (receipt_id, row["id"])).fetchone():
                db.execute("UPDATE receipts SET category=? WHERE id=?", (snapshot["category"], receipt_id))
            db.executemany("UPDATE receipt_items SET category=?,category_source=?,updated_at=? WHERE id=? AND receipt_id=?",
                           [(category, category_source, now(), item_id, receipt_id) for item_id, category, category_source in snapshot["items"]])
        elif row["previous"] == "dining":
            self.apply_one_category(db, receipt_id)
        else:
            db.execute("UPDATE receipts SET one_category=0 WHERE id=?", (receipt_id,))
            latest = db.execute("SELECT x.result_json FROM extraction_runs x JOIN receipts r ON r.document_id=x.document_id WHERE r.id=? AND x.status='succeeded' "
                                "ORDER BY x.created_at DESC,x.id DESC LIMIT 1", (receipt_id,)).fetchone()
            normalized = (json.loads(latest[0]).get("normalized") or {}) if latest and latest[0] else {}
            merchant = db.execute("SELECT m.canonical_name FROM receipts r LEFT JOIN merchants m ON m.id=r.merchant_id WHERE r.id=?", (receipt_id,)).fetchone()[0]
            self.recategorise_items(db, receipt_id, normalized.get("items") or [], merchant)

    def recategorise_items(self, db, receipt_id, rows, merchant):
        """A receipt leaves dining with its items kept (FR-13): each item that isn't the user's takes the category memory holds for it, else the
        reading's (rows: the items of a reading, found by item_keys) as on any receipt. An item the reading doesn't list (a line you added never
        is) keeps its category unless memory has one. The caller clears one_category and rebuilds the splits."""
        remembered = self.remembered_categories(db, merchant) if merchant else {}
        answers = dict(zip(self.item_keys(rows), rows))
        stored = [dict(item) for item in db.execute("SELECT id,description,line_total_minor,category_source,added_key FROM receipt_items WHERE receipt_id=? "
                                                    "ORDER BY added_key IS NOT NULL,position", (receipt_id,))]  # Lines you added last, so they never take a reading's key.
        for item, key in zip(stored, self.item_keys(stored)):
            answer = answers.pop(key, None) if item["added_key"] is None else None  # A line you added takes memory's category only.
            if item["category_source"] == "user":
                continue
            category = remembered.get(normalize_name(item["description"]))
            if category:
                choice = (category, "memory")
            elif answer is not None:
                category = receipt_category(answer.get("category"), legacy=True)
                choice = (category, "model" if category else None)
            else:
                continue
            db.execute("UPDATE receipt_items SET category=?,category_source=?,updated_at=? WHERE id=?", (*choice, now(), item["id"]))

    @staticmethod
    def one_category(receipt):
        """Whether a receipt (a row or the dict split_inputs makes) counts wholly under its own category: a dining receipt FR-10 has
        applied to (docs/money.md "Item categories and splits"). Every rebuild reads this and none sets it (D8)."""
        return bool(receipt["one_category"]) and receipt["receipt_kind"] == "dining" and receipt["document_kind"] == "receipt"

    @staticmethod
    def category_corrected(db, receipt_id):
        """Whether a category correction of yours stands for the receipt: the latest correction of its category isn't an undo back to the
        first one's earlier value (as worked_out_tip reads the tip's). A kind change to dining leaves a category that stands (D42)."""
        corrections = db.execute("SELECT previous,value,reason FROM record_corrections WHERE record_type='receipt' AND record_id=? AND field='category' ORDER BY id",
                                 (receipt_id,)).fetchall()
        return bool(corrections) and not (corrections[-1]["reason"] == UNDO_REASON and corrections[-1]["value"] == corrections[0]["previous"])

    @staticmethod
    def apply_one_category(db, receipt_id):
        """FR-10 for a dining receipt: it counts wholly under its category from now on, and every item not categorised by the user
        stores that category with source receipt (D20). The caller rebuilds the splits. Called on FR-14's events only: a reading of
        the receipt, a kind change to dining, and Edit details changing its category (docs/money.md "Item categories and splits")."""
        row = db.execute("SELECT category,receipt_kind,document_kind FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        if row is None or row["receipt_kind"] != "dining" or row["document_kind"] != "receipt":
            return
        db.execute("UPDATE receipts SET one_category=1 WHERE id=?", (receipt_id,))
        if row["category"]:
            db.execute("UPDATE receipt_items SET category=?,category_source='receipt',updated_at=? WHERE receipt_id=? AND coalesce(category_source,'')<>'user'",
                       (row["category"], now(), receipt_id))

    @staticmethod
    def category_column(db, row):
        """Whether the receipt's item table shows its Category column (FR-11). Hidden only for a dining receipt whose every item's share counts
        under the receipt's category: from the receipt's own split (item rows with no charge) when it has one, else from the categories the
        split would use. Every other kind keeps it."""
        if row["document_kind"] != "receipt" or row["receipt_kind"] != "dining":
            return True
        fallback = row["category"] or "uncategorized"
        found = [item[0] for item in db.execute("SELECT category FROM category_splits WHERE receipt_id=? AND transaction_id IS NULL AND receipt_item_id IS NOT NULL",
                                                 (row["id"],))]
        if not found and not Ledger.one_category(row):
            found = [item[0] or fallback for item in db.execute("SELECT category FROM receipt_items WHERE receipt_id=? AND review_status<>'rejected'", (row["id"],))]
        return any(category != fallback for category in found)

    def refresh_item_sum(self, db, receipt_id):
        """After a receipt's or bill's lines change (a line added, changed, removed or put back by Undo, a read line's price corrected or
        deleted): its stored "Item line totals … do not equal the subtotal …" warning is worked out again from the lines as they stand, by
        the reading's own check (finance/document_checks.py item_sum_check). It goes when they add up, takes the new sum when they still
        don't, and comes back when a change breaks a sum that matched. No other warning is touched. A warning added back to a record that
        was verified automatically sends it to needs_review, as refresh_paid does for its notes; a record you confirmed keeps its status,
        and removing or updating the warning never changes a status (docs/money.md "Corrections")."""
        row = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        if row is None or row["review_status"] == "rejected":
            return
        stored = json.loads(row["validation_json"])
        old = [issue for issue in stored if issue.startswith(document_checks.ITEM_SUM)]
        derived = any(document_checks.SUBTOTAL_DERIVED in issue for issue in old)  # A subtotal the reading worked out keeps its wording.
        items = [{**item, "details": json.loads(item.pop("details_json") or "null")} for item in
                 (dict(item) for item in db.execute("SELECT line_total_minor,discount_minor,details_json FROM receipt_items WHERE receipt_id=? ORDER BY position", (receipt_id,)))]
        printed = row["printed_total_minor"] if row["printed_total_minor"] is not None else row["total_minor"]  # As net_subtotal reads the discount.
        amounts = {"subtotal_minor": row["subtotal_minor"], "discount_minor": row["discount_minor"], "tax_minor": row["tax_minor"], "tip_minor": row["tip_minor"],
                   "total_minor": printed, "charges": document_checks.summary_charges(items)}
        _, mismatch = document_checks.item_sum_check(items, amounts, row["currency"], derived)
        if ([mismatch] if mismatch else []) == old:
            return
        kept = [issue for issue in stored if issue not in old]
        if mismatch:  # In the place the old warning held, else last, as a reading adds it.
            at = stored.index(old[0]) if old else len(kept)
            kept.insert(min(at, len(kept)), mismatch)
        added = bool(mismatch) and not old
        review = ("needs_review", None) if added and row["review_source"] != "user" else (row["review_status"], row["review_source"])
        db.execute("UPDATE receipts SET validation_json=?,review_status=?,review_source=?,updated_at=? WHERE id=?",
                   (json.dumps(kept), *review, now(), receipt_id))

    def refresh_splits(self, db, receipt_id=None):
        """Rebuild the category shares of one receipt (or every receipt) and of each charge linked to it."""
        if receipt_id is None:
            db.execute("DELETE FROM category_splits")
            for (receipt,) in db.execute("SELECT DISTINCT receipt_id FROM receipt_items").fetchall():
                self.refresh_splits(db, receipt)
            return
        db.execute("DELETE FROM category_splits WHERE receipt_id=?", (receipt_id,))
        found = self.split_inputs(db, receipt_id)
        if found is None:
            return
        receipt, items, charges, shared = found
        for transaction_id, target, currency in charges:
            shares = self.shares(receipt, items, target, currency, shared)
            db.executemany("INSERT INTO category_splits(receipt_id,transaction_id,receipt_item_id,category,amount_minor) VALUES(?,?,?,?,?)",
                           [(receipt_id, transaction_id, None if index is None else items[index]["id"], category, amount) for index, category, amount in shares])

    @staticmethod
    def tax_lines(db, receipt_id):
        return [{"ref": tax_ref(row), "code": row["code"], "rate_text": row["rate_text"],
                 "taxable": row["taxable_minor"], "amount": row["amount_minor"],
                 "covers": json.loads(row["covers_json"]) if row["covers_json"] else None}
                for row in db.execute("SELECT * FROM receipt_tax_lines WHERE receipt_id=? AND removed=0 ORDER BY position", (receipt_id,))]

    def coverage_inputs(self, db, receipt_id):
        if self.lines_open(db, "receipt", receipt_id)["document_kind"] == "bill":
            raise ValueError("Tax coverage is only for receipts.")
        lines = self.tax_lines(db, receipt_id)
        if not lines:
            raise ValueError("This receipt has no tax lines.")
        items = [dict(row) for row in db.execute("SELECT tax_code,line_total_minor,discount_minor FROM receipt_items "
                                                "WHERE receipt_id=? AND review_status<>'rejected' ORDER BY position", (receipt_id,))]
        return items, lines

    def suggest_tax_coverage(self, receipt_id):
        with self.store.connection() as db:
            return splits.suggest_coverage(*self.coverage_inputs(db, receipt_id))

    def set_tax_coverage(self, receipt_id, coverage, none, reason=None):
        with self.store.transaction(), self.store.connection() as db:
            items, lines = self.coverage_inputs(db, receipt_id)
            if set(coverage) != {line["ref"] for line in lines}:
                raise ValueError("Choose coverage for exactly the current tax lines.")
            choice = {line["ref"]: sorted(set(map(splits.printed_code, coverage[line["ref"]]))) for line in lines}
            selected = set().union(*choice.values())
            excluded = set(map(splits.printed_code, none))
            if selected & excluded or selected | excluded != set(tax_marks(items)):
                raise ValueError("Assign every current mark to tax lines or to none.")
            choice["_none"] = sorted(excluded)
            latest = self.latest_coverage(db, receipt_id)
            change = self.write_coverage(db, receipt_id, json.dumps(choice), latest["value"] if latest else None, reason)
            self.resolve_coverage(db, receipt_id)
            self.refresh_taxed(db, receipt_id)
            self.refresh_splits(db, receipt_id)
        return {"record": self.record("receipt", receipt_id), "correction_ids": [change]}

    @staticmethod
    def latest_coverage(db, receipt_id, before=None):
        return db.execute("SELECT id,value FROM record_corrections WHERE record_type='receipt' AND record_id=? "
                          "AND field='tax_coverage' AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT 1",
                          (receipt_id, before, before)).fetchone()

    @staticmethod
    def write_coverage(db, receipt_id, value, previous, reason):
        return db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,reason,actor,created_at) "
                          "VALUES('receipt',?,'tax_coverage',?,?,?,?,?)",
                          (receipt_id, value, previous, clean_reason(reason), actor.current(), now())).lastrowid

    def undo_coverage(self, db, receipt_id, row):
        prior = self.latest_coverage(db, receipt_id, row["id"])
        undo = self.write_coverage(db, receipt_id, row["previous"], row["value"], UNDO_REASON)
        self.resolve_coverage(db, receipt_id, undo=undo, prior=prior and prior["id"])
        self.refresh_taxed(db, receipt_id)
        self.refresh_splits(db, receipt_id)

    @staticmethod
    def tax_state(receipt):
        details = json.loads(receipt["details_json"] or "{}")
        return details, details.setdefault(TAX_STATE, {"amounts": {}, "held": [], "undone": [], "restore": {}})

    @staticmethod
    def write_tax_field(db, receipt_id, field, value, previous, reason):
        return db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,reason,actor,created_at) "
                          "VALUES('receipt',?,?,?,?,?,?,?)",
                          (receipt_id, field, value, previous, clean_reason(reason), actor.current(), now())).lastrowid

    @staticmethod
    def set_tax_field(db, line, name, value):
        column = "removed" if name == "removed" else TAX_FIELDS[name][0]
        if name == "removed":
            value = int(value == "1")
        db.execute(f"UPDATE receipt_tax_lines SET {column}=?,updated_at=? WHERE id=?", (value, now(), line["id"]))

    def release_tax_hold(self, db, receipt_id, state, row):
        if row["id"] in state["held"]:
            state["held"].remove(row["id"])
            self.forget_held_reasons(db, receipt_id, [tax_held_prefix(row["field"], row["value"])])

    def tax_receipt(self, db, receipt_id):
        receipt = self.lines_open(db, "receipt", receipt_id)
        if receipt["document_kind"] == "bill":
            raise ValueError("Tax lines are only for receipts.")
        return receipt

    def tax_values(self, db, receipt, changes, line=None):
        if not changes or changes.keys() - TAX_FIELDS.keys():
            raise ValueError("Choose fields to correct.")
        values = {name: tax_value(name, text, receipt["currency"]) for name, text in changes.items()}
        if "label" in values and (not line or values["label"] != splits.printed_code(line["code"])):
            if any(splits.printed_code(other["code"]) == values["label"] for other in self.tax_lines(db, receipt["id"])):
                raise ValueError("Another tax line already has that label.")
        return values

    def add_tax_line(self, receipt_id, key, changes, reason=None):
        self.check_added_key(key)
        with self.store.transaction(), self.store.connection() as db:
            receipt = self.tax_receipt(db, receipt_id)
            field = ADDED_TAX + key
            ids = []
            if not db.execute("SELECT 1 FROM record_corrections WHERE record_type='receipt' AND record_id=? AND field=?",
                              (receipt_id, field)).fetchone():
                values = self.tax_values(db, receipt, {"label": None, **changes})
                value = json.dumps({column: values.get(name) for name, (column, _) in TAX_FIELDS.items()})
                ids.append(self.change_added_tax(db, receipt_id, field, value, None, reason))
        return {"record": self.record("receipt", receipt_id), "correction_ids": ids}

    def change_added_tax(self, db, receipt_id, field, value, previous, reason):
        change = self.write_tax_field(db, receipt_id, field, value, previous, reason)
        key = field[len(ADDED_TAX):]
        if value is None:
            db.execute("DELETE FROM receipt_tax_lines WHERE receipt_id=? AND added_key=?", (receipt_id, key))
        elif previous is None:
            self.restore_added_tax(db, receipt_id, field)
        else:
            line = json.loads(value)
            db.execute("UPDATE receipt_tax_lines SET code=?,rate_text=?,taxable_minor=?,amount_minor=?,updated_at=? "
                       "WHERE receipt_id=? AND added_key=?",
                       (line["code"], line["rate_text"], line["taxable_minor"], line["amount_minor"], now(), receipt_id, key))
        self.resolve_coverage(db, receipt_id)
        self.refresh_taxed(db, receipt_id)
        self.refresh_splits(db, receipt_id)
        return change

    @staticmethod
    def restore_added_tax(db, receipt_id, field=None):
        """Reserve each chain's original place after the read rows so Undo never moves another line."""
        chains = db.execute("SELECT c.field,c.value,versions.ordinal FROM record_corrections c JOIN "
                            "(SELECT row_number() OVER (ORDER BY min(id)) AS ordinal,max(id) AS last "
                            "FROM record_corrections WHERE record_type='receipt' AND record_id=? "
                            "AND field GLOB 'added_tax_line:*' GROUP BY field) versions ON c.id=versions.last "
                            "WHERE c.value IS NOT NULL AND (? IS NULL OR c.field=?)", (receipt_id, field, field)).fetchall()
        if not chains:
            return False
        position = db.execute("SELECT coalesce(max(position),0) FROM receipt_tax_lines WHERE receipt_id=? AND added_key IS NULL",
                              (receipt_id,)).fetchone()[0]
        for chain in chains:
            index = position + chain["ordinal"]
            line = json.loads(chain["value"])
            db.execute("INSERT INTO receipt_tax_lines(receipt_id,position,code,rate_text,taxable_minor,amount_minor,locator_json,"
                       "added_key,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (receipt_id, index, line["code"], line["rate_text"], line["taxable_minor"], line["amount_minor"],
                        json.dumps({"added": True}), chain["field"][len(ADDED_TAX):], now(), now()))
        return True

    def remove_tax_line(self, receipt_id, ref):
        return self._change_tax_line(receipt_id, ref, None, None)

    def correct_tax_line(self, receipt_id, ref, changes, reason=None):
        return self._change_tax_line(receipt_id, ref, changes, reason)

    def _change_tax_line(self, receipt_id, ref, changes, reason):
        with self.store.transaction(), self.store.connection() as db:
            receipt = self.tax_receipt(db, receipt_id)
            line = db.execute("SELECT * FROM receipt_tax_lines WHERE receipt_id=? AND removed=0 "
                              "AND (read_key=? OR 'added:' || added_key=?)", (receipt_id, ref, ref)).fetchone()
            if not line:
                raise ValueError("Choose a current tax line.")
            values = self.tax_values(db, receipt, changes, line) if changes is not None else {"removed": "1"}
            if line["added_key"]:
                field = ADDED_TAX + line["added_key"]
                previous = db.execute("SELECT value FROM record_corrections WHERE record_type='receipt' AND record_id=? "
                                      "AND field=? ORDER BY id DESC LIMIT 1", (receipt_id, field)).fetchone()[0]
                value = None
                if changes is not None:
                    updated = json.loads(previous)
                    updated.update({TAX_FIELDS[name][0]: v for name, v in values.items()})
                    value = json.dumps(updated)
                ids = [] if previous == value else [self.change_added_tax(db, receipt_id, field, value, previous, reason)]
            else:
                ids = self.change_read_tax(db, receipt, line, values, reason)
        return {"record": self.record("receipt", receipt_id), "correction_ids": ids}

    def change_read_tax(self, db, receipt, line, values, reason):
        receipt_id, currency, ref = receipt["id"], receipt["currency"], line["read_key"]
        details, state = self.tax_state(receipt)
        ids = []
        for name, value in values.items():
            old = None if name == "removed" else line[TAX_FIELDS[name][0]]
            if old == value:
                continue
            field = f"tax_line:{ref}:{name}"
            previous = db.execute("SELECT * FROM record_corrections WHERE record_type='receipt' AND record_id=? "
                                  "AND field=? ORDER BY id DESC LIMIT 1", (receipt_id, field)).fetchone()
            if previous:
                self.release_tax_hold(db, receipt_id, state, previous)
            change = self.write_tax_field(db, receipt_id, field, tax_text(name, value, currency), tax_text(name, old, currency), reason)
            state["amounts"][str(change)] = json.loads(line["read_json"])["amount_minor"]
            ids.append(change)
            self.set_tax_field(db, line, name, value)
        if ids:
            db.execute("UPDATE receipts SET details_json=? WHERE id=?", (json.dumps(details), receipt_id))
            if "removed" in values:
                self.resolve_coverage(db, receipt_id)
            self.refresh_taxed(db, receipt_id)
            self.refresh_splits(db, receipt_id)
        return ids

    @staticmethod
    def tax_field_fit(state, change, name, baseline, currency):
        remembered = state["amounts"][str(change["id"])]
        value = change["value"]
        if name in ("amount", "taxable") and value is not None:
            value = to_minor(value, currency)
        fits = baseline is not None and (baseline["amount_minor"] == remembered or
                                         name == "amount" and baseline["amount_minor"] == value)
        return fits, value, remembered

    def undo_tax_field(self, db, receipt_id, row):
        receipt = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        details, state = self.tax_state(receipt)
        _, ref, name = row["field"].split(":")
        line = db.execute("SELECT * FROM receipt_tax_lines WHERE receipt_id=? AND read_key=?", (receipt_id, ref)).fetchone()
        prior = db.execute("SELECT id FROM record_corrections WHERE record_type='receipt' AND record_id=? "
                           "AND field=? AND id<? ORDER BY id DESC LIMIT 1", (receipt_id, row["field"], row["id"])).fetchone()
        prior_id = state["restore"].get(str(prior["id"]), prior["id"]) if prior else None
        restored = line[TAX_FIELDS[name][0]] if line and name != "removed" else None
        if row["id"] in state["held"]:
            # Keep the prior pointer for replay without changing this reading.
            self.release_tax_hold(db, receipt_id, state, row)
        elif line:
            baseline = json.loads(line["read_json"])
            restored = None if name == "removed" else baseline[TAX_FIELDS[name][0]]
            if prior_id:
                change = db.execute("SELECT * FROM record_corrections WHERE id=?", (prior_id,)).fetchone()
                fits, value, _ = self.tax_field_fit(state, change, name, baseline, receipt["currency"])
                if fits:
                    restored = value
                else:
                    prior_id = None
            self.set_tax_field(db, line, name, restored)
        undo = self.write_tax_field(db, receipt_id, row["field"], tax_text(name, restored, receipt["currency"]), row["value"], UNDO_REASON)
        state["restore"][str(undo)] = prior_id
        state["undone"].append(undo)
        db.execute("UPDATE receipts SET details_json=? WHERE id=?", (json.dumps(details), receipt_id))
        if name == "removed":
            self.resolve_coverage(db, receipt_id)
        self.refresh_taxed(db, receipt_id)
        self.refresh_splits(db, receipt_id)

    def replay_tax_fields(self, db, receipt_id):
        latest = db.execute("SELECT id,field,value FROM record_corrections WHERE id IN "
                            "(SELECT max(id) FROM record_corrections WHERE record_type='receipt' "
                            "AND record_id=? AND field GLOB 'tax_line:*' GROUP BY field)", (receipt_id,)).fetchall()
        if not latest:
            return False
        receipt = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        details, state = self.tax_state(receipt)
        applied = False

        def amount(minor):
            return money(minor, receipt["currency"])["decimal"] if minor is not None else "no amount"

        for row in latest:
            active = state["restore"].get(str(row["id"]), row["id"])
            if not active:
                continue
            change = row if active == row["id"] else db.execute("SELECT id,value FROM record_corrections WHERE id=?", (active,)).fetchone()
            _, ref, name = row["field"].split(":")
            line = db.execute("SELECT * FROM receipt_tax_lines WHERE receipt_id=? AND read_key=?", (receipt_id, ref)).fetchone()
            baseline = json.loads(line["read_json"]) if line else None
            fits, value, remembered = self.tax_field_fit(state, change, name, baseline, receipt["currency"])
            self.release_tax_hold(db, receipt_id, state, row)
            if fits:
                self.set_tax_field(db, line, name, value)
                applied = True
                continue
            state["held"].append(row["id"])
            prefix = tax_held_prefix(row["field"], change["value"])
            why = "it no longer prints" if not line else f"it now prints {amount(baseline['amount_minor'])}, not {amount(remembered)}"
            issues = json.loads(db.execute("SELECT validation_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()[0])
            issues.append(f"{prefix} {why}. Check the tax lines and make the change again.")
            db.execute("UPDATE receipts SET validation_json=?,review_status='needs_review',review_source=NULL WHERE id=?",
                       (json.dumps(issues), receipt_id))
        db.execute("UPDATE receipts SET details_json=? WHERE id=?", (json.dumps(details), receipt_id))
        return applied

    def apply_tax_evidence(self, db, receipt_id):
        """After replacing the reading, resolve against the complete new set of lines."""
        added = self.restore_added_tax(db, receipt_id)
        applied = self.replay_tax_fields(db, receipt_id)
        return self.resolve_coverage(db, receipt_id) or applied or added

    def resolve_coverage(self, db, receipt_id, undo=None, prior=None):
        """Apply one whole choice or hold it. Only an absent local choice uses the incoming baseline."""
        latest = self.latest_coverage(db, receipt_id)
        rows = db.execute("SELECT id,read_key,added_key,read_json,removed FROM receipt_tax_lines WHERE receipt_id=? ORDER BY position",
                          (receipt_id,)).fetchall()
        lines = [line for line in rows if not line["removed"]]
        source_changed = False
        if rows:
            source_changed = db.execute("UPDATE receipts SET tax_source='tax_lines' WHERE id=? AND tax_source IS NOT 'tax_lines'",
                                        (receipt_id,)).rowcount
        elif db.execute("UPDATE receipts SET tax_source=read_tax_source WHERE id=? AND tax_source IS NOT read_tax_source",
                        (receipt_id,)).rowcount:
            db.execute("UPDATE receipt_items SET taxed=read_taxed WHERE receipt_id=?", (receipt_id,))
        choice = None
        missing = []
        if latest:
            details, state = self.tax_state(db.execute("SELECT details_json FROM receipts WHERE id=?", (receipt_id,)).fetchone())
            if undo:
                state["restore"][str(undo)] = state["restore"].get(str(prior), prior)
                state["undone"].append(undo)
            active = state["restore"].get(str(latest["id"]), latest["id"])
            if active:
                choice = json.loads(db.execute("SELECT value FROM record_corrections WHERE id=?", (active,)).fetchone()[0])
                refs = {tax_ref(line) for line in lines}
                missing = [ref for ref in choice if ref != "_none" and ref not in refs]
            held = state["held"]
            held[:] = [cid for cid in held if not db.execute("SELECT 1 FROM record_corrections WHERE id=? AND field='tax_coverage'", (cid,)).fetchone()]
            if missing:
                held.append(latest["id"])
            db.execute("UPDATE receipts SET details_json=? WHERE id=?", (json.dumps(details), receipt_id))
        baseline = {}
        has_baseline = False
        issue = None
        if choice is None:
            # A delivered choice belongs to the entire original set, including suppressed rows.
            baseline = {line["id"]: json.loads(line["read_json"] or "{}").get("covers") for line in rows}
            has_baseline = any(value is not None for value in baseline.values())
            if has_baseline and (len(lines) != len(rows) or None in baseline.values()):
                issue = f"{COVERAGE_HELD} coverage from the family copy is incomplete or a tax line is missing. Check the tax lines."
        elif missing:
            label = tax_label(db, receipt_id, missing[0])
            issue = f"{COVERAGE_HELD} tax line {label} is missing. Check the tax lines."
        self.forget_held_reasons(db, receipt_id, [COVERAGE_HELD])
        if issue:
            validation = db.execute("SELECT validation_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()[0]
            db.execute("UPDATE receipts SET validation_json=?,review_status='needs_review',review_source=NULL WHERE id=?",
                       (json.dumps([*json.loads(validation), issue]), receipt_id))
        for line in rows:
            covers = None
            if not issue and not line["removed"]:
                covers = baseline[line["id"]] if choice is None else {"marks": choice.get(tax_ref(line), []), "none": choice["_none"]}
            db.execute("UPDATE receipt_tax_lines SET covers_json=? WHERE id=?", (json.dumps(covers) if covers is not None else None, line["id"]))
        return has_baseline or bool(latest) or bool(source_changed)

    @staticmethod
    def refresh_taxed(db, receipt_id):
        """Recompute flags after a mark changes using the same rules as extraction.tax_codes."""
        source, legend = db.execute("SELECT tax_source,tax_legend_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        totals, covered = {}, None
        if source == "tax_lines":
            lines = Ledger.tax_lines(db, receipt_id)
            if lines and all(line["covers"] is not None for line in lines):
                covered = {mark for line in lines for mark in line["covers"]["marks"]}
            for line in lines:
                code, amount = splits.printed_code(line["code"]), line["amount"]
                if not code:
                    continue
                previous = totals.get(code, 0)
                totals[code] = None if previous is None or amount is None else previous + amount
        elif source == "legend" and legend:
            legend = json.loads(legend)
        else:
            return  # Printed flags, or an older reading without stored meanings.
        items = db.execute("SELECT id,tax_code FROM receipt_items WHERE receipt_id=?", (receipt_id,)).fetchall()
        for item_id, mark in items:
            mark = splits.printed_code(mark)
            if covered is not None:
                taxed = mark in covered
            elif source == "tax_lines":
                found = [amount for code, amount in totals.items() if code in mark]
                taxed = len(found) == 1 and (found[0] is None or found[0] > 0)
            else:
                meanings = {flag for code, flag in legend.items() if code in mark}
                taxed = meanings.pop() if len(meanings) == 1 else None
            db.execute("UPDATE receipt_items SET taxed=? WHERE id=?", (taxed, item_id))

    @staticmethod
    def split_inputs(db, receipt_id):
        """(receipt as a dict with its tax_lines, items, [(transaction id or None, target, currency)], shared part) for dividing a
        receipt by item category, or None when it has no total or no items."""
        receipt = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        items = [dict(row) for row in db.execute("SELECT id,description,line_total_minor,discount_minor,taxed,tax_code,category,member_id,details_json,paid_minor "
                                                 "FROM receipt_items WHERE receipt_id=? AND review_status<>'rejected' ORDER BY position", (receipt_id,))]
        if receipt is None or receipt["total_minor"] is None or not items:
            return None
        # A Paid you set is kept as a magnitude: the line's sign signs it, and a line of no amount takes the receipt's direction (as a price does).
        for item in items:
            paid, line = item.pop("paid_minor"), item["line_total_minor"] or 0
            item["paid"] = None if paid is None else -paid if line < 0 or (not line and Ledger.effective_receipt_direction(db, receipt) == "return") else paid
        # What the receipt prints outside its subtotal as items (Shipping): net_subtotal and discount_off count them (FR-162, decision D-P6).
        charges = document_checks.summary_charges([{**item, "details": json.loads(item["details_json"] or "null")} for item in items])
        for item in items:
            del item["details_json"]
        # The per-code tax lines (magnitudes, in printed order) and which rule set them up travel with the receipt (finance/splits.py tax_parts).
        receipt = {**receipt, "charges": charges, "tax_lines": Ledger.tax_lines(db, receipt_id)}
        targets = [(None, receipt["total_minor"], receipt["currency"])] + [(row["id"], -row["amount_minor"], row["currency"]) for row in db.execute(
            "SELECT t.id,t.amount_minor,t.currency FROM transaction_receipt_links l JOIN transactions t ON t.id=l.transaction_id "
            "WHERE l.receipt_id=? AND l.review_status<>'rejected'", (receipt_id,))]
        shared = db.execute("SELECT share_minor,total_minor,member_id FROM record_shares WHERE record_type='receipt' AND record_id=?", (receipt_id,)).fetchone()
        return receipt, items, targets, shared

    @staticmethod
    def tax_plan(receipt, items):
        """How this receipt's tax is shared (finance/splits.py tax_parts), from split_inputs' receipt and items."""
        return splits.tax_parts(items, receipt["tax_minor"], receipt.get("tax_lines"), receipt.get("tax_source"), receipt["currency"])

    @staticmethod
    def net_subtotal(receipt, charges=0):
        """The printed subtotal plus the summary charges printed outside it (Shipping), less an order-wide discount taken off it (finance/splits.py
        discount_off), which allocate() then shares by item amount like any other order-wide discount. charges is an argument, never read from receipt,
        which is a `receipts` row where the page checks its totals; every caller passes the receipt's own (split_inputs', 0 for a bill)."""
        subtotal, discount = receipt["subtotal_minor"], receipt["discount_minor"] if "discount_minor" in receipt.keys() else None
        if subtotal is None:
            return None
        return subtotal + charges - splits.discount_off(subtotal, discount, receipt["tax_minor"], receipt["tip_minor"],
                                                        receipt["printed_total_minor"] if "printed_total_minor" in receipt.keys() and receipt["printed_total_minor"] is not None
                                                        else receipt["total_minor"], charges)

    @staticmethod
    def shares(receipt, items, target, currency, shared, recorder=NULL, tip_category=None, problems=None):
        """One charge's (or the receipt's own) division by item category, summing to target. A live recorder gets the
        last pass: the one whose rounding gives the stored shares (finance/traces.py split). tip_category marks the tip's own
        row (finance/ledger.py record: FR-27) and changes nothing else. problems, a list, gets splits.pin's answer when an item
        has a Paid you set (paid_problem reads it)."""
        args = (items, Ledger.net_subtotal(receipt, receipt["charges"]), receipt["tax_minor"], receipt["tip_minor"])
        parts = Ledger.tax_plan(receipt, items).parts
        wholly = {"one_category": Ledger.one_category(receipt), "tip_category": tip_category}
        last = lambda final: recorder if final else NULL
        printed = receipt["printed_total_minor"] if "printed_total_minor" in receipt.keys() else None
        # Items whose Paid you set take it exactly, and the others share the rest (finance/splits.py pin); that pass is the one a recorder gets.
        pinned = {index: item["paid"] for index, item in enumerate(items) if item.get("paid") is not None}

        def pin(rows, amount, final):
            found = splits.pin(rows, pinned, amount, items, receipt["category"], last(final), receipt["currency"])
            if problems is not None:
                problems.append(found)
            return found.rows
        if currency == receipt["currency"] and printed is not None:
            # Paid partly by gift card: divided as printed, then resized to the amount paid, each category keeping its proportion.
            shares = splits.scale(splits.allocate(*args, printed, receipt["category"], tax_parts=parts, **wholly), target, last(not shared and not pinned), items, currency)
            shares = pin(shares, target, not shared) if pinned else shares
        elif currency == receipt["currency"]:
            shares = splits.allocate(*args, target, receipt["category"], last(not shared and not pinned), currency, parts, **wholly)
            shares = pin(shares, target, not shared) if pinned else shares
        else:  # A card charge in another currency: share the receipt in its own currency (with your Paid amounts, which are in it), then resize to the charge.
            shares = splits.allocate(*args, receipt["total_minor"], receipt["category"], tax_parts=parts, **wholly)
            shares = pin(shares, receipt["total_minor"], False) if pinned else shares
            shares = splits.scale(shares, target, last(not shared), items, currency)
        if shared and shared["member_id"]:  # Shared by line: this person's own lines and their part of the rest (docs/family.md).
            shares = splits.scale(splits.by_line(shares, items, shared["member_id"]), charge_share(target, shared["share_minor"], shared["total_minor"]),
                                  recorder, items, currency)
        elif shared:  # Each category keeps its proportion of this person's part.
            shares = splits.scale(shares, charge_share(target, shared["share_minor"], shared["total_minor"]), recorder, items, currency)
        return shares

    def set_item_category(self, receipt_id, position, category):
        """The user's category for one receipt item, remembered for the same item from the same seller."""
        category = receipt_category(category)
        if category is None:
            raise ValueError("Choose a category from the list.")
        with self.store.connection() as db:
            item = db.execute("SELECT i.*,m.canonical_name AS merchant FROM receipt_items i JOIN receipts r ON r.id=i.receipt_id "
                              "LEFT JOIN merchants m ON m.id=r.merchant_id WHERE i.receipt_id=? AND i.position=?", (receipt_id, position)).fetchone()
            if item is None:
                raise ValueError("Receipt item not found.")
            if not self.category_column(db, db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()):  # FR-12: nothing is written.
                raise ValueError(CATEGORY_REFUSED)
            db.execute("UPDATE receipt_items SET category=?,category_source='user',updated_at=? WHERE id=?", (category, now(), item["id"]))
            db.execute("INSERT INTO item_category_memory(merchant_key,item_key,category,updated_at) VALUES(?,?,?,?) "
                       "ON CONFLICT(merchant_key,item_key) DO UPDATE SET category=excluded.category,updated_at=excluded.updated_at",
                       (normalize_name(item["merchant"]), normalize_name(item["description"]), category, now()))
            self.refresh_splits(db, receipt_id)
        return {"receipt_id": receipt_id, "position": position, "category": category, "category_source": "user"}

    def publish_asset(self, record, source):
        """A loan statement's balance as the forecast loan for its account (docs/planning.md "Assets and loans"); investment
        statements go to finance/investments.py. One row per account: a newer statement updates it and returns it to
        proposed; an older one changes nothing."""
        kind, institution = record["asset_kind"], " ".join(record["institution"].split())
        label = record.get("account_name") or "Loan"
        identity = record.get("last_four") or normalize_name(record.get("account_name")) or "-"
        key = f"{kind}|{normalize_name(institution)}|{identity}|{record['currency']}"
        name = f"{institution} {label}{' ' + record['last_four'] if record.get('last_four') else ''}"[:80]
        values = {"value_minor": record["value_minor"], "as_of": record["period_end"], "blob_hash": source["blob_hash"], "document_id": source["document_id"],
                  "extraction_run_id": source["run_id"], "validation_json": json.dumps(record["issues"]), "updated_at": now()}
        if kind == "loan":
            values.update({"monthly_payment_minor": record.get("monthly_payment_minor")} if record.get("monthly_payment_minor") is not None else {})
            values.update({"annual_rate_bp": record["annual_rate_bp"]} if record.get("annual_rate_bp") is not None else {})
        with self.store.connection() as db:
            existing = db.execute("SELECT * FROM assets WHERE account_key=?", (key,)).fetchone()
            if existing:
                if existing["as_of"] > record["period_end"]:
                    return {"record_type": "asset", "id": existing["id"], "status": "kept_newer"}
                # Re-extracting the statement the user already decided on changes nothing.
                if existing["blob_hash"] == source["blob_hash"] and existing["as_of"] == record["period_end"] and existing["review_status"] in ("verified", "rejected"):
                    return {"record_type": "asset", "id": existing["id"], "status": "kept_reviewed"}
                db.execute(f"UPDATE assets SET {','.join(f'{column}=?' for column in values)},review_status='proposed' WHERE id=?", (*values.values(), existing["id"]))
                return {"record_type": "asset", "id": existing["id"], "status": "published"}
            columns = {**values, "name": name, "kind": kind, "currency": record["currency"], "source": "statement", "account_key": key,
                       "review_status": "proposed", "created_at": now()}
            columns.setdefault("annual_rate_bp", 0)
            asset_id = db.execute(f"INSERT INTO assets({','.join(columns)}) VALUES({','.join('?' * len(columns))})", tuple(columns.values())).lastrowid
        return {"record_type": "asset", "id": asset_id, "status": "published"}

    def publish_statement(self, record, source, status, origin="user"):
        """origin: who makes the account if the statement needs a new one (account_in). The first statement into an account
        that waits for Confirm is published `proposed`, whatever the checks found, except a family's delivery, which the family
        confirmed (docs/money.md "New statements wait for you"). A re-read that moves the statement to another account removes
        the unconfirmed account it leaves empty, in this transaction."""
        card = record["statement_type"] == "credit_card"
        # A bank statement's account is the type it prints (savings for "Chase Savings"), checking when none is printed.
        printed = None if card else PRINTED_ACCOUNT_TYPES.get(((record.get("details") or {}).get("account_type") or {}).get("text"))
        kind = "credit_card" if card else printed or "checking"
        with self.store.connection() as db:
            # A statement you decided is kept as you reviewed it, before any account is looked for or made (a re-read that
            # prints another last four must not leave a new empty account behind).
            before = db.execute("SELECT id,account_id,review_status,review_source FROM statements WHERE blob_hash=?", (source["blob_hash"],)).fetchone()
            if before and before["review_status"] in ("verified", "rejected") and before["review_source"] == "user":
                # What this reading found beside what was kept, so the page can say when they differ (a card statement first
                # recorded as a bank one with no rows): the decided record never changes silently, and never without the user.
                kept_type = db.execute("SELECT statement_type FROM statements WHERE id=?", (before["id"],)).fetchone()[0]
                kept_rows = db.execute("SELECT count(*) FROM transactions WHERE statement_id=?", (before["id"],)).fetchone()[0]
                return self._published("statement", before["id"], False, account_id=before["account_id"], review_status=before["review_status"],
                                       account_confirmed=self.account_confirmed(db, before["account_id"]),
                                       kept={"statement_type": kept_type, "rows": kept_rows},
                                       reading={"statement_type": record["statement_type"], "rows": len(record["transactions"]), "issues": len(record["issues"])})
            account = (printed and self.find_account(db, record["institution"], (printed,), record["last_four"])
                       or self.find_account(db, record["institution"], statement_types(kind), record["last_four"])
                       or self.imported_into(db, source["blob_hash"], statement_types(kind), record["last_four"], record["currency"]))
            account = account or self.account_in(db, record["institution"], kind, record["currency"], last_four=record["last_four"], origin=origin)
            if printed and account["account_type"] in PRINTED_ACCOUNT_TYPES.values() and account["account_type"] != printed:
                account = self.retype_account(db, account, printed)
            if account["currency"] != record["currency"]:
                raise ValueError("The statement currency differs from its account's currency; nothing was published.")
            # FR-04: the first statement into an account that waits always waits for your Confirm.
            account_confirmed = self.account_confirmed(db, account["id"])
            if status == "verified" and not account_confirmed and origin != "family":
                status = "proposed"
            statement_id, written = self._upsert(db, "statements", source, {
                "account_id": account["id"], "statement_type": record["statement_type"], "period_start": record["period_start"],
                "period_end": record["period_end"], "issue_date": None, "due_date": record.get("due_date"),
                "opening_balance_minor": record.get("opening_balance_minor"), "closing_balance_minor": record.get("closing_balance_minor"),
                "statement_balance_minor": record.get("statement_balance_minor"), "minimum_payment_minor": record.get("minimum_payment_minor"),
                "summary_json": json.dumps(record["summary"]), "currency": record["currency"], "review_status": status,
                "validation_json": json.dumps(record["issues"]), "reconciliation": "awaiting",
                # Printed summary details, shown and checked only: what counts doesn't change (FR-29). The printed account type
                # picks the account above (docs/documents.md "Pay stub and statement fields").
                "details_json": json.dumps(record["details"]) if record.get("details") else None})
            if not written:
                return self._published("statement", statement_id, False, account_id=account["id"], review_status=status, account_confirmed=account_confirmed)
            self.add_evidence(db, "statement", statement_id, source, record["locator"])
            self.apply_corrections(db, "statement", statement_id)
            # Rows from an earlier extraction the user has not decided (unreviewed or accepted automatically) that no other source supports.
            # A row this reading finds again (same fingerprint) keeps its id, so its tags, links and category stay; it takes the new
            # reading's text. A row it no longer finds is removed, unless the user worked on it: then it stays and the statement waits in Review.
            found = set(fingerprints(account["id"], record["transactions"]))
            earlier = db.execute(
                "SELECT t.id,t.source_fingerprint FROM transactions t WHERE t.statement_id=? AND t.origin='extraction' "
                "AND (t.review_status IN ('proposed','needs_review') OR t.review_source='automatic') "
                "AND NOT EXISTS(SELECT 1 FROM financial_evidence_links e WHERE e.record_type='transaction' AND e.record_id=t.id AND e.source_key NOT LIKE 'extraction:%')",
                (statement_id,)).fetchall()
            refresh = {row["id"] for row in earlier if row["source_fingerprint"] in found}
            missing = [row["id"] for row in earlier if row["source_fingerprint"] not in found]
            kept = [transaction for transaction in missing if self.user_worked_on(db, transaction)]
            for transaction in refresh:  # Cited from this reading only, below.
                db.execute("DELETE FROM financial_evidence_links WHERE record_type='transaction' AND record_id=? AND blob_hash=? AND source_key LIKE 'extraction:%'",
                           (transaction, source["blob_hash"]))
            for transaction in set(missing) - set(kept):
                self.remove_transaction(db, transaction)
            inserted, duplicates = self.insert_transactions(db, account, record["transactions"], "extraction", source, statement_id, status, refresh)
            self.reapply_transaction_corrections(db, refresh)
            if kept:
                issues = [*record["issues"], f"This reading no longer finds {len(kept)} transaction{'s' if len(kept) > 1 else ''} you worked on; "
                          "they were kept. Check them against the statement."]
                db.execute("UPDATE statements SET review_status='needs_review',review_source=NULL,validation_json=? WHERE id=?", (json.dumps(issues), statement_id))
                status = "needs_review"
            # FR-06: a re-read that moved the statement leaves its old account; if that account waits and holds nothing, it goes.
            if before and before["account_id"] != account["id"]:
                self.remove_if_empty(db, before["account_id"])
        return self._published("statement", statement_id, True, account_id=account["id"], inserted=len(inserted), duplicates=len(duplicates), kept=len(kept),
                               review_status=status, account_confirmed=account_confirmed)

    def remove_if_empty(self, db, account_id):
        """Remove an account that waits for Confirm and has no statement, transaction or import record, in the caller's
        transaction. A confirmed account is never removed here. Returns whether it was removed."""
        if self.account_confirmed(db, account_id) or db.execute(
                "SELECT EXISTS(SELECT 1 FROM statements WHERE account_id=:a) OR EXISTS(SELECT 1 FROM transactions WHERE account_id=:a) "
                "OR EXISTS(SELECT 1 FROM transaction_imports WHERE account_id=:a)", {"a": account_id}).fetchone()[0]:
            return False
        self._remove_account(db, account_id)
        return True

    @staticmethod
    def delete_counts(db, account_id):
        """What deleting the account removes or releases, counted in the caller's transaction (FR-10). Receipts, pay stubs and
        links count when they are verified or proposed: those are the ones that stop counting a purchase or a pay stub on its own."""
        t = "SELECT id FROM transactions WHERE account_id=:a"
        one = lambda sql: db.execute(sql, {"a": account_id}).fetchone()[0]  # noqa: E731
        live = "review_status IN ('verified','proposed')"
        return {
            "statements": one("SELECT count(*) FROM statements WHERE account_id=:a"),
            "transactions": one("SELECT count(*) FROM transactions WHERE account_id=:a"),
            "imports": one("SELECT count(*) FROM transaction_imports WHERE account_id=:a"),
            "receipts": one(f"SELECT count(DISTINCT receipt_id) FROM transaction_receipt_links WHERE {live} AND transaction_id IN ({t})"),
            "pay_stubs": one(f"SELECT count(DISTINCT income_record_id) FROM transaction_income_links WHERE {live} AND transaction_id IN ({t})"),
            "transfer_links": one(f"SELECT count(*) FROM transaction_links WHERE link_type='transfer' AND {live} "
                                  f"AND (from_transaction_id IN ({t}) OR to_transaction_id IN ({t}))"),
            "refund_links": one(f"SELECT count(*) FROM transaction_links WHERE link_type='refund' AND {live} "
                                f"AND (from_transaction_id IN ({t}) OR to_transaction_id IN ({t}))"),
            "recurring_payments": one("SELECT count(*) FROM recurring_obligations WHERE account_id=:a AND kind='subscription'"),
            "recurring_bills": one("SELECT count(*) FROM recurring_obligations WHERE account_id=:a AND kind='bill'"),
            "category_rules": one("SELECT count(*) FROM category_rules WHERE account_id=:a")}

    @classmethod
    def delete_token(cls, db, account_id, counts):
        """Names the account's records as they stand: the counts, and every statement and transaction with its last change and
        every import record. A statement recorded, a re-read, an import or a reconcile in between changes it (FR-14)."""
        state = {"counts": counts,
                 "statements": [[row[0], row[1]] for row in db.execute("SELECT id,updated_at FROM statements WHERE account_id=? ORDER BY id", (account_id,))],
                 "transactions": [[row[0], row[1]] for row in db.execute("SELECT id,updated_at FROM transactions WHERE account_id=? ORDER BY id", (account_id,))],
                 "imports": [row[0] for row in db.execute("SELECT id FROM transaction_imports WHERE account_id=? ORDER BY id", (account_id,))]}
        return hashlib.sha256(json.dumps(state, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    @staticmethod
    def family_rows(db, account_id):
        """Family rows in this library that point at the account's statements and transactions (docs/money.md "Deleting an account"):
        who the family routed each statement to, corrections the family sent or received, and evidence from a family delivery."""
        s, t = "SELECT id FROM statements WHERE account_id=:a", "SELECT id FROM transactions WHERE account_id=:a"
        one = lambda sql: db.execute(sql, {"a": account_id}).fetchone()[0]  # noqa: E731
        return (one(f"SELECT count(*) FROM family_assignments WHERE record_type='statement' AND record_id IN ({s})")
                + one(f"SELECT count(*) FROM family_corrections WHERE (record_type='statement' AND record_id IN ({s})) "
                      f"OR (record_type='transaction' AND record_id IN ({t}))")
                + one(f"SELECT count(*) FROM financial_evidence_links WHERE source_key LIKE 'family:%' AND ((record_type='statement' AND record_id IN ({s})) "
                      f"OR (record_type='transaction' AND record_id IN ({t})))"))

    def delete_preview(self, account_id):
        """What Delete would remove, for the dialog (FR-10), with the token Delete must send back (FR-14). `family` holds the rows
        in this library; the manager adds what the family's own copy holds."""
        with self.store.connection() as db:
            account = self.account(account_id, db)
            counts = self.delete_counts(db, account_id)
            return {"account": account, "counts": counts, "family": {"rows": self.family_rows(db, account_id), "copy": None},
                    "token": self.delete_token(db, account_id, counts)}

    def delete_account(self, account_id, token):
        """Remove the account with every statement, transaction and import record in it, in one transaction (FR-11, FR-15). Refused,
        changing nothing, when the account changed since the preview that gave `token` (FR-14). Documents are not touched (FR-13)."""
        with self.store.connection() as db:
            # The write lock first: a Record or import that lands meanwhile waits, and the token is checked against what it left.
            db.execute("BEGIN IMMEDIATE")
            self.account(account_id, db)
            counts = self.delete_counts(db, account_id)
            if token != self.delete_token(db, account_id, counts):
                raise AccountChanged("This account changed since you opened Delete; check the counts again.")
            self._remove_account(db, account_id)
        return {"deleted": account_id, "counts": counts}

    @staticmethod
    def _remove_account(db, account_id):
        """Remove an account and everything that belongs only to its statements, transactions and import records, in the caller's
        transaction (docs/money.md "Deleting an account"). The account row goes last: with foreign keys on it can only go after
        its children. FR-06's removal of an empty account is the same code with nothing to remove in steps 1 to 5. Migration 073
        does the empty case for the accounts it removes. Documents and readings are never touched."""
        a = {"a": account_id}
        t, s = "SELECT id FROM transactions WHERE account_id=:a", "SELECT id FROM statements WHERE account_id=:a"
        # 1. What hangs off the account's transactions. The other side of a link (a receipt, a pay stub, a transaction of another
        #    account) stays. An investment event that named one forgets it, as reconcile's unlink does.
        for table in ("transaction_receipt_links", "transaction_income_links", "category_splits", "tax_tags", "investment_payment_rejections"):
            db.execute(f"DELETE FROM {table} WHERE transaction_id IN ({t})", a)
        db.execute(f"DELETE FROM transaction_links WHERE from_transaction_id IN ({t}) OR to_transaction_id IN ({t})", a)
        db.execute(f"UPDATE investment_events SET transaction_id=NULL,transaction_previous_type=NULL,transaction_link=NULL WHERE transaction_id IN ({t})", a)
        # 2. A transaction of another account that one of these replaced counts again (R2); the pointer goes, the row stays.
        db.execute(f"UPDATE transactions SET replaced_by=NULL WHERE account_id<>:a AND replaced_by IN ({t})", a)
        # 3. Rows that name a record by type and id, with no foreign key. Ids are reused once deleted, so none may stay behind.
        for table in ("financial_evidence_links", "review_events", "reconciliation_issues", "record_corrections", "family_corrections",
                      "family_assignments", "donation_checks"):
            db.execute(f"DELETE FROM {table} WHERE (record_type='transaction' AND record_id IN ({t})) OR (record_type='statement' AND record_id IN ({s}))", a)
        # 4. Open questions whose candidates include one of these transactions. They are machine questions: the reconcile after
        #    the delete asks again where it is still ambiguous.
        doomed = {row[0] for row in db.execute(t, a)}
        if doomed:
            for issue_id, detail in db.execute("SELECT id,detail_json FROM reconciliation_issues WHERE status='open'").fetchall():
                try:
                    candidates = set(json.loads(detail or "{}").get("candidate_transaction_ids") or ())
                except (ValueError, AttributeError, TypeError):
                    continue
                if candidates & doomed:
                    db.execute("DELETE FROM reconciliation_issues WHERE id=?", (issue_id,))
        # 5. The records themselves.
        db.execute("DELETE FROM transactions WHERE account_id=:a", a)
        db.execute("DELETE FROM statements WHERE account_id=:a", a)
        db.execute("DELETE FROM transaction_imports WHERE account_id=:a", a)
        # 6. Rules for the account go. A recurring payment or bill and an investment account keep their own rows (OD-4, FR-11).
        db.execute("DELETE FROM category_rules WHERE account_id=:a", a)
        db.execute("DELETE FROM tax_rules WHERE account_id=:a", a)
        db.execute("UPDATE recurring_obligations SET account_id=NULL WHERE account_id=:a", a)
        db.execute("UPDATE investment_accounts SET ledger_account_id=NULL WHERE ledger_account_id=:a", a)
        # 7. The account.
        db.execute("DELETE FROM accounts WHERE id=:a", a)

    @staticmethod
    def user_worked_on(db, transaction_id):
        """Whether the user categorised, corrected, tagged or matched a transaction (a machine proposal does not count)."""
        return db.execute(
            "SELECT EXISTS(SELECT 1 FROM transactions WHERE id=:t AND category_source='user') "
            "OR EXISTS(SELECT 1 FROM record_corrections WHERE record_type='transaction' AND record_id=:t) "
            "OR EXISTS(SELECT 1 FROM transaction_receipt_links WHERE transaction_id=:t AND review_status='verified') "
            "OR EXISTS(SELECT 1 FROM transaction_links WHERE :t IN (from_transaction_id,to_transaction_id) AND review_status='verified') "
            "OR EXISTS(SELECT 1 FROM transaction_income_links WHERE transaction_id=:t AND review_status='verified') "
            "OR EXISTS(SELECT 1 FROM tax_tags WHERE transaction_id=:t AND (source='user' OR review_status='verified')) "
            "OR EXISTS(SELECT 1 FROM investment_events WHERE transaction_id=:t AND transaction_link='user')",
            {"t": transaction_id}).fetchone()[0] == 1

    @staticmethod
    def remove_transaction(db, transaction_id):
        """Delete a transaction no reading supports, with the machine-made rows that point at it. Tags, splits and
        payment rejections go by cascade; the typed-ID rows are removed here, as emptying Trash does."""
        db.execute("DELETE FROM transaction_receipt_links WHERE transaction_id=?", (transaction_id,))
        db.execute("DELETE FROM transaction_income_links WHERE transaction_id=?", (transaction_id,))
        db.execute("DELETE FROM transaction_links WHERE ? IN (from_transaction_id,to_transaction_id)", (transaction_id,))
        for table in ("financial_evidence_links", "reconciliation_issues", "review_events"):
            db.execute(f"DELETE FROM {table} WHERE record_type='transaction' AND record_id=?", (transaction_id,))
        db.execute("DELETE FROM transactions WHERE id=?", (transaction_id,))

    def publish_bill(self, record, source, status):
        """A bill as a receipt (docs/money.md "Bills and their lines"): it counts its new charges (total_minor) on its due
        date, by its lines' categories, until the payment that paid it replaces it. A bill sent by a family before bills had
        lines carries only its amount due, which is then its total."""
        items = [{"description": line["description"], "line_total_minor": line["line_total_minor"], "category": line.get("category"),
                  "line_kind": line.get("line_kind"), "line_type": line.get("line_type"), "line_holder": line.get("line_holder"),
                  "member_id": line.get("member_id"), "member_source": line.get("member_source"), "quantity": line.get("quantity"),
                  "unit_price_minor": line.get("unit_price_minor"), "details": line.get("details"),
                  "locator": line.get("locator") or {}} for line in record.get("items", [])]
        total = record.get("total_minor", record.get("amount_due_minor"))
        if "total_minor" not in record and total is not None and ((record.get("details") or {}).get("due_now") or {}).get("minor") == total:
            total = None  # FR-143: a due-now amount is never what a bill counts, not even as the fallback to the amount due.
        # The bill's own category, for lines that have none: the category most of its money is in.
        spent: dict = {}
        for item in items:
            if receipt_category(item["category"]) and item["line_total_minor"]:
                spent[item["category"]] = spent.get(item["category"], 0) + item["line_total_minor"]
        category = record.get("category") or (max(sorted(spent), key=lambda name: spent[name]) if spent else None)
        receipt = {"merchant": record["provider"], "purchase_date": record.get("due_date") or record.get("issue_date"), "subtotal_minor": None,
                   "tax_minor": None, "tip_minor": None, "total_minor": total, "currency": record["currency"], "issues": record["issues"],
                   "locator": record["locator"], "items": items, "category": category, "recurrence": record.get("recurrence"),
                   "document_kind": "bill", "issue_date": record.get("issue_date"), "due_date": record.get("due_date"),
                   "period_start": record.get("period_start"), "period_end": record.get("period_end"),
                   "amount_due_minor": record.get("amount_due_minor"), "account_last_four": record.get("last_four") or record.get("account_last_four"),
                   "invoice": record.get("invoice"),
                   # Its kind and that kind's printed details (docs/documents.md "Bill kinds"); None for a bill read without kinds.
                   "bill_kind": record.get("bill_kind"), "details": record.get("details"),
                   "total_from_lines": bool(record.get("total_from_lines"))}
        return {**self.publish_receipt(receipt, source, status), "document_kind": "bill"}

    def publish_income(self, record, source, status):
        with self.store.connection() as db:
            income_id, written = self._upsert(db, "income_records", source, {
                "payer_merchant_id": self.merchant(db, record["payer_or_employer"]) if record["payer_or_employer"] else None,
                "pay_date": record["pay_date"], "period_start": record["period_start"], "period_end": record["period_end"],
                "gross_pay_minor": record["gross_pay_minor"], "net_pay_minor": record["net_pay_minor"], "taxes_minor": record["taxes_minor"],
                "deductions_minor": record["deductions_minor"], "currency": record["currency"], "review_status": status,
                "gross_pay_ytd_minor": record.get("gross_pay_ytd_minor"), "net_pay_ytd_minor": record.get("net_pay_ytd_minor"),
                "work_state": record.get("work_state"), "pay_frequency": record.get("pay_frequency"),
                "validation_json": json.dumps(record["issues"]),
                # Printed labels and guard results (docs/documents.md "Pay stub and statement fields"), null when there are none.
                "details_json": json.dumps(record["details"]) if record.get("details") else None})
            if written:
                self.add_evidence(db, "income_record", income_id, source, record["locator"])
                self.apply_corrections(db, "income_record", income_id)
                # Read again, a line keeps its id by position, so Extract again of a file of several stubs rewrites identical rows (FR-69).
                # Only the lines a reading wrote are replaced; a line you added waits out of the way and follows them (docs/money.md "Reading a
                # statement or receipt again"). Positions among the read lines are what ids and corrections are matched by.
                earlier = {row["position"]: row["id"] for row in db.execute("SELECT id,position FROM income_lines WHERE income_record_id=? AND added_key IS NULL", (income_id,))}
                keys_before = {key for _, key in self.income_line_keys(db, income_id)}
                db.execute("DELETE FROM income_lines WHERE income_record_id=? AND added_key IS NULL", (income_id,))
                db.execute("UPDATE income_lines SET position=-position WHERE income_record_id=? AND added_key IS NOT NULL", (income_id,))
                db.executemany("INSERT INTO income_lines(id,income_record_id,position,description,line_group,category,current_minor,ytd_minor,locator_json,"
                               "details_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                               [(earlier.get(position), income_id, position, line["description"], line["line_group"], line["category"], line["current_minor"],
                                 line["ytd_minor"], json.dumps(line["locator"]), json.dumps(line["details"]) if line.get("details") else None, now(), now())
                                for position, line in enumerate(record.get("lines", []), 1)])
                for number, (line_id,) in enumerate(db.execute("SELECT id FROM income_lines WHERE income_record_id=? AND added_key IS NOT NULL ORDER BY -position",
                                                               (income_id,)).fetchall(), len(record.get("lines", [])) + 1):
                    db.execute("UPDATE income_lines SET position=? WHERE id=?", (number, line_id))
                self.apply_income_line_corrections(db, income_id)
                self.note_added_pay_lines_found_again(db, income_id, keys_before)
        return self._published("income_record", income_id, written, lines=len(record.get("lines", [])))

    def note_added_pay_lines_found_again(self, db, income_id, keys_before):
        """A reading that now finds a pay line (one the reading before didn't) with the group and this period's amount of a line you added asks you
        to check: both stay and the stub goes back to To check, one note per added line (docs/money.md "Reading a statement or receipt again")."""
        added = [dict(row) for row in db.execute("SELECT * FROM income_lines WHERE income_record_id=? AND added_key IS NOT NULL ORDER BY position", (income_id,))]
        found = [dict(line) for line, key in self.income_line_keys(db, income_id) if key not in keys_before]
        if not added or not found:
            return
        currency, stored = db.execute("SELECT currency,validation_json FROM income_records WHERE id=?", (income_id,)).fetchone()
        notes = self.added_lines_found_again(added, found, "current_minor", currency, groups=True)
        if notes:
            db.execute("UPDATE income_records SET review_status='needs_review',review_source=NULL,validation_json=? WHERE id=?",
                       (json.dumps([*json.loads(stored), *notes]), income_id))

    def pay_stub_twin(self, record, source):
        """The other pay stubs a stub about to be published looks like (FR-84, FR-85): {"original": id or None, "same_date": bool}, or None when
        there are none. Only a non-rejected pay stub recorded before this one counts (a lower id; any, while this one is not recorded yet), so the
        first recorded keeps counting and Extract again gives the same answer. original: the same employer, pay date, net pay and currency (the
        stub's identity, docs/money.md "Money rules"); same_date: the same employer and pay date with another net pay (a reissue, which counts)."""
        if not record.get("payer_or_employer") or not record.get("pay_date") or record.get("net_pay_minor") is None or not record.get("currency"):
            return None
        with self.store.connection() as db:
            payer = db.execute("SELECT id FROM merchants WHERE normalized_name=?", (normalize_name(record["payer_or_employer"]),)).fetchone()
            if payer is None:
                return None
            mine = db.execute("SELECT id FROM income_records WHERE blob_hash=? AND segment=?", (source["blob_hash"], source.get("segment", 0))).fetchone()
            others = db.execute("SELECT id,net_pay_minor,currency FROM income_records WHERE payer_merchant_id=? AND pay_date=? AND review_status<>'rejected' "
                                "AND id<? ORDER BY id", (payer["id"], record["pay_date"], mine["id"] if mine else 2 ** 62)).fetchall()
        same = [row["id"] for row in others if row["net_pay_minor"] == record["net_pay_minor"] and row["currency"] == record["currency"]]
        return {"original": same[0] if same else None, "same_date": bool(others)} if others else None

    def reject_automatically(self, income_id, original_id=None):
        """Stop counting a pay stub (rejected, automatic) unless the user decided it. original_id: the stub it repeats, which must still count."""
        with self.store.connection() as db:
            if original_id is not None and not db.execute("SELECT 1 FROM income_records WHERE id=? AND id<>? AND review_status<>'rejected'",
                                                          (original_id, income_id)).fetchone():
                return False
            return bool(db.execute("UPDATE income_records SET review_status='rejected',review_source='automatic',updated_at=? WHERE id=? "
                                   "AND review_source IS NOT 'user'", (now(), income_id)).rowcount)

    def mark_void(self, income_id):
        """A pay stub printed VOID is recorded but counts nowhere (FR-85). A stub the user decided is left alone; True when it was marked."""
        return self.reject_automatically(income_id)

    def mark_duplicate(self, income_id, original_id):
        """A pay stub that repeats another counts nowhere (FR-84, FR-85). A stub the user decided is left alone, and so is one whose original no
        longer counts; True when it was marked. Extract again of the stub lets it count when its original is rejected or deleted."""
        return self.reject_automatically(income_id, original_id)

    def bill_twin(self, record, source):
        """The other bills a bill about to be published looks like (FR-134): {"original": id or None, "same_date": bool}, or None when there are none.
        Only a non-invoice bill recorded before this one that still counts is a twin (a lower id; any, while this one is not recorded yet), so the first
        recorded keeps counting and Extract again gives the same answer. Bills of one provider, due date (else issue date) and account (when both print
        a last four) are compared: original: the same amount due and currency; same_date: another amount due (a corrected bill, which counts).
        An invoice is never a twin, and never has one."""
        provider, day = record.get("provider"), record.get("due_date") or record.get("issue_date")
        if record.get("invoice") or not provider or not day or record.get("amount_due_minor") is None or not record.get("currency"):
            return None
        last_four = record.get("last_four") or record.get("account_last_four")
        with self.store.connection() as db:
            merchant = db.execute("SELECT id FROM merchants WHERE normalized_name=?", (normalize_name(provider),)).fetchone()
            if merchant is None:
                return None
            mine = db.execute("SELECT id FROM receipts WHERE blob_hash=? AND segment=?", (source["blob_hash"], source.get("segment", 0))).fetchone()
            others = db.execute("SELECT id,amount_due_minor,currency,account_last_four FROM receipts WHERE document_kind='bill' AND invoice_json IS NULL "
                                "AND merchant_id=? AND coalesce(due_date,issue_date)=? AND review_status<>'rejected' AND id<? ORDER BY id",
                                (merchant["id"], day, mine["id"] if mine else 2 ** 62)).fetchall()
        others = [row for row in others if not last_four or not row["account_last_four"] or row["account_last_four"] == last_four]
        same = [row["id"] for row in others if row["amount_due_minor"] == record["amount_due_minor"] and row["currency"] == record["currency"]]
        return {"original": same[0] if same else None, "same_date": bool(others)} if others else None

    def reject_receipt_automatically(self, receipt_id, original_id=None):
        """Stop counting a bill (rejected, automatic) unless the user decided it, and rebuild its category shares. original_id: the bill it repeats,
        which must still count. True when it was marked."""
        with self.store.connection() as db:
            if original_id is not None and not db.execute("SELECT 1 FROM receipts WHERE id=? AND id<>? AND review_status<>'rejected'",
                                                          (original_id, receipt_id)).fetchone():
                return False
            marked = bool(db.execute("UPDATE receipts SET review_status='rejected',review_source='automatic',updated_at=? WHERE id=? "
                                     "AND review_source IS NOT 'user'", (now(), receipt_id)).rowcount)
            if marked:
                self.refresh_splits(db, receipt_id)
            return marked

    def mark_bill_void(self, receipt_id):
        """A bill printed VOID is recorded but counts nowhere (FR-133). A bill the user decided is left alone; True when it was marked."""
        return self.reject_receipt_automatically(receipt_id)

    def mark_bill_duplicate(self, receipt_id, original_id):
        """A bill that repeats another counts nowhere (FR-134). A bill the user decided is left alone, and so is one whose original no longer counts;
        True when it was marked. Extract again of the bill lets it count when its original is rejected or deleted."""
        return self.reject_receipt_automatically(receipt_id, original_id)

    # Deterministic CSV/XLSX import ---------------------------------------------

    def table_rows(self, document_id, digest, currency, mapping):
        """Parse the preserved, hash-verified bytes; never the Inbox or Library file."""
        document, version = self.store.document_version(document_id, digest)
        if document["deleted_at"]:
            raise ValueError("Restore the document from Trash before importing it.")
        suffix = extension(document["relative_path"])
        if suffix not in TABLES:
            raise ValueError("Transaction import supports CSV and XLSX documents.")
        blob = self.store.blob_path(version["hash"])
        if blob.stat().st_size > MAX_BYTES:
            raise ValueError("The file exceeds the 32 MiB transaction import limit.")
        data = blob.read_bytes()
        if hashlib.sha256(data).hexdigest() != version["hash"]:
            raise ValueError("Preserved evidence failed its integrity check. Nothing was imported.")
        return version, parse_transactions(data, suffix, currency, mapping)

    def preview_import(self, document_id, currency, mapping=None, digest=None, pdf=None):
        if self.is_pdf(document_id):
            return self.preview_pdf_import(document_id, digest, mapping=mapping, currency=currency, **(pdf or {}))
        if pdf:
            raise ValueError(PDF_ONLY)
        try:
            _, (rows, used, issues, counts) = self.table_rows(document_id, digest, currency, mapping)
        except MappingError as exc:  # Readable file; the user must choose a column or date order.
            return {"error": str(exc), "mapping": exc.mapping, "issues": [], "rows": [], "totals": None,
                    "counts": {"parsed": 0, "rejected": 0, "blank": 0, "columns": exc.columns}}
        return {"error": None, "mapping": used, "issues": issues[:200], "counts": counts, **preview(rows, currency_code(currency))}

    def import_transactions(self, document_id, account_id, mapping=None, digest=None, pdf=None):
        if self.is_pdf(document_id):
            choices = {name: value for name, value in (pdf or {}).items() if name != "account_type"}  # The account's own type is used.
            return self.import_pdf_transactions(document_id, digest, account_id=account_id, mapping=mapping, **choices)
        if pdf:
            raise ValueError(PDF_ONLY)
        account = self.account(account_id)
        version, (rows, used, issues, counts) = self.table_rows(document_id, digest, account["currency"], mapping)
        import_id = uuid.uuid4().hex
        source = {"document_id": document_id, "blob_hash": version["hash"], "source_key": "import:" + import_id}
        with self.store.connection() as db:
            inserted, duplicates = self.insert_transactions(db, account, rows, "import", source)
            db.execute("INSERT INTO transaction_imports VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (import_id, document_id, version["hash"], account["id"], json.dumps(used), counts["parsed"], len(inserted),
                        len(duplicates), counts["rejected"], json.dumps(issues[:200]), now()))
        return {"import_id": import_id, "account_id": account["id"], "inserted": len(inserted), "duplicates": len(duplicates),
                "rejected": counts["rejected"], "issues": issues[:200], "mapping": used}

    # Deterministic PDF import ---------------------------------------------------
    # The rows come from the PDF's saved reading (finance/pdf_import.py, docs/documents.md "PDFs"). Neither the preview nor
    # the import opens the PDF beyond hashing it, and neither calls a model.

    def is_pdf(self, document_id):
        with self.store.connection() as db:
            row = db.execute("SELECT relative_path FROM occurrences WHERE id=?", (document_id,)).fetchone()
        return row is not None and extension(row["relative_path"]) == ".pdf"

    def pdf_reading(self, db, document_id, digest, reading_id=None):
        """(document, version, run, PDFResult) for the document's current content and its current reading, after every
        check that the reading still describes the preserved bytes (FR-22). Raises ValueError, naming the next step."""
        document = db.execute("SELECT * FROM occurrences WHERE id=?", (document_id,)).fetchone()
        if document is None:
            raise ValueError("Document not found.")
        selected = digest or document["current_hash"]
        version = db.execute("SELECT * FROM versions WHERE occurrence_id=? AND hash=?", (document_id, selected)).fetchone()
        if version is None:
            raise ValueError("This content version does not belong to the document.")
        if document["deleted_at"]:
            raise ValueError("Restore the document from Trash before importing it.")
        if selected != document["current_hash"]:  # document_version accepts any earlier version, so it can't tell (plan P8).
            raise ValueError("This document changed since the preview; preview again.")
        try:
            intact = digest_file(self.store.blob_path(version["hash"])) == version["hash"]
        except OSError:
            intact = False
        if not intact:
            raise ValueError(PDF_INTEGRITY)
        # The reading the library shows as this document's text (library/storage.py text_run_id).
        run = db.execute("SELECT * FROM parse_runs WHERE blob_hash=? AND status IN ('succeeded','partial') AND parser_version<>'receipt-ocr-v1' "
                         "ORDER BY created_at DESC LIMIT 1", (version["hash"],)).fetchone()
        if run is None:
            raise ValueError("Read this document first.")
        if reading_id is not None and reading_id != run["id"]:
            raise ValueError("This document was read again since the preview; preview again.")
        saved = safe_path(self.store.root / "extracted" / run["id"] / "result.json") if re.fullmatch(r"[a-f0-9]{32}", run["id"]) else None
        try:
            if saved is None or not run["result_json"] or saved.stat().st_size > PDF_EVIDENCE_BYTES:
                raise ValueError(PDF_INTEGRITY)
            # Both copies are read the same way, so the comparison is of what the reading holds, not of how it was written.
            stored, written = read_result(json.loads(run["result_json"])), read_result(json.loads(saved.read_bytes()))
        except (OSError, ValueError) as exc:  # pydantic's ValidationError and JSON errors are ValueErrors.
            raise ValueError(PDF_INTEGRITY) from exc
        if not isinstance(stored, PDFResult):
            raise ValueError(pdf_import.NO_LAYOUT)
        if stored.model_dump() != written.model_dump() or stored.input_hash != version["hash"]:
            raise ValueError(PDF_INTEGRITY)
        return dict(document), dict(version), dict(run), stored

    def pdf_refusal(self, db, blob_hash):
        """What a PDF is already recorded as, which Record decided and an import must not contradict (FR-19), or None."""
        kinds = (("SELECT CASE WHEN EXISTS(SELECT 1 FROM receipts WHERE blob_hash=? AND review_status<>'rejected' AND document_kind='bill') THEN 'bill' "
                  "WHEN EXISTS(SELECT 1 FROM receipts WHERE blob_hash=? AND review_status<>'rejected') THEN 'receipt' END"),
                 "SELECT CASE WHEN EXISTS(SELECT 1 FROM income_records WHERE blob_hash=? AND review_status<>'rejected') THEN 'pay stub' END",
                 "SELECT CASE WHEN EXISTS(SELECT 1 FROM tax_forms WHERE blob_hash=? AND review_status<>'rejected') THEN 'tax form' END",
                 "SELECT CASE WHEN EXISTS(SELECT 1 FROM investment_valuations WHERE blob_hash=? AND review_status<>'rejected') THEN 'investment statement' END")
        for query in kinds:
            kind = db.execute(query, (blob_hash,) * query.count("?")).fetchone()[0]
            if kind:
                return f"This PDF is recorded as a {kind}."
        return None

    @staticmethod
    def imported_into(db, blob_hash, account_types, last_four, currency):
        """The one account of these types, last four and currency that rows of this very file were imported into, or None. A
        statement recorded after its rows were imported (Add missed transactions made the account, under a name the statement
        doesn't print) joins that account rather than making a second one whose rows would count twice."""
        rows = db.execute(f"SELECT DISTINCT a.* FROM transaction_imports i JOIN accounts a ON a.id=i.account_id WHERE i.blob_hash=? AND a.active=1 "
                          f"AND a.account_type IN ({','.join('?' * len(account_types))}) AND coalesce(a.account_last_four,'')=? AND a.currency=?",
                          (blob_hash, *account_types, last_four or "", currency)).fetchall()
        return dict(rows[0]) if len(rows) == 1 else None

    def account_match(self, db, last_fours, document_currency, home_currency=None, blob_hash=None):
        """The one active account in the document's currency whose last four the document prints, or None (FR-13).
        last_fours: each distinct NNNN found, with the page of its first occurrence. When several print it, the one this file's
        rows were imported into before is the match (blob_hash), so a second Add missed transactions finds its own rows."""
        currency = document_currency or home_currency or "USD"
        found = [dict(row) for row in db.execute(f"SELECT a.* FROM accounts a WHERE a.active=1 AND a.currency=? AND {CONFIRMED} ORDER BY a.id", (currency,))
                 if row["account_last_four"] in last_fours]
        reason = None
        if len(found) > 1 and blob_hash:
            imported = {row[0] for row in db.execute("SELECT account_id FROM transaction_imports WHERE blob_hash=?", (blob_hash,))}
            found, reason = [account for account in found if account["id"] in imported], "this file's rows were imported into it before"
        if len(found) != 1:
            return None
        four = found[0]["account_last_four"]
        text = f"Matched …{four} printed on page {last_fours[four]}" + (f"; {reason}" if reason else "")
        return {"account_id": found[0]["id"], "last_four": four, "page": last_fours[four], "text": text}

    def row_status(self, db, account, fingerprints, blob_hash):
        """Per row, in order: New, rejected earlier, or already recorded, with where from (FR-16, FR-17). Reads only.
        A fingerprint never matches a manual entry (manual rows store manual:<uuid>)."""
        found = {}
        for start in range(0, len(fingerprints), 500):
            chunk = fingerprints[start:start + 500]
            for row in db.execute(f"SELECT t.id,t.source_fingerprint,t.review_status,{COUNTABLE} AS counted FROM transactions t "
                                  f"WHERE t.account_id=? AND t.source_fingerprint IN ({','.join('?' * len(chunk))})", (account["id"], *chunk)):
                found[row["source_fingerprint"]] = dict(row)
        sources = {}
        for start in range(0, len(found), 500):
            chunk = [row["id"] for row in list(found.values())[start:start + 500]]
            for link in db.execute("SELECT e.record_id,e.source_key,e.blob_hash,o.relative_path FROM financial_evidence_links e JOIN occurrences o ON o.id=e.document_id "
                                   f"WHERE e.record_type='transaction' AND e.record_id IN ({','.join('?' * len(chunk))}) ORDER BY e.id DESC", chunk):
                sources[link["record_id"]] = link  # Descending, so the earliest link wins.
        statuses = []
        for fingerprint in fingerprints:
            row = found.get(fingerprint)
            if row is None:
                statuses.append({"status": "new", "text": "New"})
            elif row["review_status"] == "rejected":
                statuses.append({"status": "rejected_earlier", "text": "rejected earlier"})
            else:
                link = sources.get(row["id"])
                name = link["relative_path"].replace("\\", "/").rsplit("/", 1)[-1] if link else "an earlier import"
                kind = "statement" if link and link["source_key"].startswith("extraction:") else "import"
                text = "Already recorded from this statement" if kind == "statement" and link["blob_hash"] == blob_hash else f"Already recorded from {kind} {name}"
                statuses.append({"status": "already_recorded", "text": text + ("" if row["counted"] else "; not counted until you reconcile it.")})
        return statuses

    def replacing_manual(self, db, account, lines):
        """The keys of the New lines that the reconciliation pass after the import would use to replace a manual entry (FR-17):
        a line is its entry's only candidate, by replace_manual's own rule, counting the lines this import would add. Reads only."""
        from .reconcile import manual_candidates  # reconcile.py imports this module.
        keys = set()
        for manual in db.execute("SELECT * FROM transactions WHERE origin='manual' AND account_id=? AND review_status<>'rejected' AND replaced_by IS NULL", (account["id"],)).fetchall():
            candidates = manual_candidates(db, manual, lines)
            if len(candidates) == 1 and isinstance(candidates[0], dict):
                keys.add(candidates[0]["key"])
        return keys

    def pdf_state(self, db, document_id, digest, *, reading_id=None, account_id=None, account=None, account_type=None, currency=None, home_currency=None,
                  mapping=None, tables=None, year=None, date_format=None, sign=None, ticked=None, unticked=None):
        """Everything the preview and the import share: the reading, the account in force, the analysis and the ticks. Reads only.
        account: the account row itself, for an import that has just created it inside this transaction (account_id can't see it)."""
        if mapping is not None:
            raise ValueError("Column mapping applies to CSV and XLSX files.")
        document, version, run, result = self.pdf_reading(db, document_id, digest, reading_id)
        refusal = self.pdf_refusal(db, version["hash"])
        if refusal:
            raise ValueError(refusal)
        choices = dict(tables=tables, year=year, date_format=date_format or "auto", sign=sign)
        currency = currency_code(currency) if currency else None
        account = account or (self.account(account_id, db) if account_id else None)
        match = None
        last_four = account["account_last_four"] if account else None

        def analyzed(**kwargs):
            """The engine's analysis; the date order last decided for the account (OD-2) is looked up only when the printed dates can't tell it."""
            prior = (lambda: statement_tables.prior_order(db, last_four, document_id)) if last_four else None
            try:
                return pdf_import.analyze(result, prior_order=prior, **choices, **kwargs)
            except pdf_import.PDFImportError:
                raise
            except Exception as exc:  # An engine fault is refused, nothing is written (FR-24); the log keeps the exception and run, never text.
                log_failure(log, "pdf import", exc, run=run["id"])
                raise ValueError(ENGINE_FAULT) from None
        if account is None:  # A first look finds the last fours and the document's currency, which choose the account and so the sign.
            first = analyzed(account_type=account_type, currency=currency or "USD")
            match = self.account_match(db, first.last_fours, first.document_currency, home_currency, version["hash"])
            if match and account_type is None and currency in (None, db.execute("SELECT currency FROM accounts WHERE id=?", (match["account_id"],)).fetchone()[0]):
                account = self.account(match["account_id"], db)
                last_four = account["account_last_four"]
            else:
                currency = currency or first.document_currency or home_currency or "USD"
                last_four = next(iter(first.last_fours)) if len(first.last_fours) == 1 else None
        analysis = analyzed(account_type=account["account_type"] if account else account_type, currency=account["currency"] if account else currency)
        if match is None:
            match = self.account_match(db, analysis.last_fours, analysis.document_currency, home_currency, version["hash"])
        rows = {row.key: row for row in analysis.rows}
        if set(ticked or ()) & set(unticked or ()):
            raise ValueError("A row cannot be both ticked and unticked.")
        ticks = {key: row.ticked for key, row in rows.items()}
        for key in ticked or ():
            if key in rows and not rows[key].rejected:
                ticks[key] = True
        for key in unticked or ():
            if key in rows:
                ticks[key] = False
        # Identity is worked out over every parsed row in document order, so unticking one never renumbers another (plan P3).
        parsed = [row for row in analysis.rows if not row.rejected]
        fingerprints = []
        if account and not analysis.required:
            fingerprints = list(identities(account["id"], [{"posted_date": row.posted_date, "amount_minor": row.amount_minor, "currency": row.currency} for row in parsed]))
        return {"document": document, "version": version, "run": run, "account": account, "match": match, "analysis": analysis,
                "ticks": ticks, "parsed": parsed, "fingerprints": fingerprints, "currency": account["currency"] if account else currency, "choices": choices}

    def preview_pdf_import(self, document_id, digest, *, mapping=None, account_id=None, new_account=None, account_type=None, currency=None, home_currency=None,
                           reading_id=None, tables=None, year=None, date_format=None, sign=None, ticked=None, unticked=None):
        """What importing the PDF would do, writing nothing (FR-05). With no account and no currency the currency is the
        document's, else the household's, else USD, and every row is New unless exactly one account matches (FR-13).
        new_account (a possibly typed one): an account it would find is the account in force, as at import (plan P6); otherwise its type
        and currency give the sign default and the currency checks, and every row is New."""
        with self.store.connection() as db:
            account = None
            if new_account and account_id is None:
                account = self.find_account(db, new_account["institution"], (new_account["account_type"],), new_account.get("last_four"))
                if account and account["currency"] != currency_code(new_account["currency"]):
                    account = None  # The import refuses this one; the preview still shows the rows.
                if account is None:
                    account_type, currency = account_type or new_account["account_type"], currency or new_account["currency"]
            state = self.pdf_state(db, document_id, digest, reading_id=reading_id, account_id=account_id, account=account, account_type=account_type,
                                   currency=currency, home_currency=home_currency, mapping=mapping, tables=tables, year=year, date_format=date_format,
                                   sign=sign, ticked=ticked, unticked=unticked)
            analysis, account, ticks, currency = state["analysis"], state["account"], state["ticks"], state["currency"]
            statuses, replacing = {}, set()
            if state["fingerprints"]:
                for row, status in zip(state["parsed"], self.row_status(db, account, state["fingerprints"], state["version"]["hash"])):
                    statuses[row.key] = status
                replacing = self.replacing_manual(db, account, [{"key": row.key, "posted_date": row.posted_date, "amount_minor": row.amount_minor, "currency": row.currency}
                                                                 for row in state["parsed"] if ticks[row.key] and statuses[row.key]["status"] == "new"])
        totals = {"new": [0, 0], "recorded": [0, 0]}
        rows, counts = [], {"new": 0, "already_recorded": 0, "rejected_earlier": 0}
        for row in analysis.rows:
            status = {"status": "rejected", "text": "Rejected: " + row.rejected} if row.rejected else statuses.get(row.key, {"status": "new", "text": "New"})
            ticked_now = ticks[row.key]
            if ticked_now and not row.rejected:
                counts[status["status"]] += 1
                if row.amount_minor is not None:
                    bucket = totals["new" if status["status"] == "new" else "recorded"]
                    bucket[row.amount_minor > 0] += row.amount_minor
            rows.append({"key": row.key, "page": row.page, "table_id": row.table_id, "row": row.row, "date": row.date, "description": row.description,
                         "amount": row.amount, "posted_date": row.posted_date, "amount_minor": row.amount_minor, "currency": row.currency,
                         "display_amount": format_minor(row.amount_minor, currency) if row.amount_minor is not None else None,
                         "ticked": ticked_now, "labels": row.labels + (["replaces a manual entry"] if row.key in replacing else []), "rejected": row.rejected, "status": status["status"], "status_text": status["text"],
                         "continued_from": row.continued_from, "cell_ids": row.cell_ids, "line_ids": row.line_ids, "word_ids": row.word_ids})

        def money(bucket):
            return {"outflow": format_minor(bucket[0], currency), "inflow": format_minor(bucket[1], currency), "outflow_minor": bucket[0], "inflow_minor": bucket[1]}
        left_out = sum(1 for row in state["parsed"] if not ticks[row.key])
        return {"kind": "pdf", "reading_id": state["run"]["id"], "currency": currency, "account_id": account["id"] if account else None,
                "tables": [asdict(table) for table in analysis.tables], "rows": rows, "issues": [asdict(issue) for issue in analysis.issues],
                "counts": {**analysis.counts, "left_out": left_out, **counts}, "required": analysis.required,
                "required_messages": [REQUIRED[item] for item in analysis.required], "blocked": analysis.blocked,
                "totals": money(totals["new"]), "already_recorded_totals": money(totals["recorded"]), "account_match": state["match"],
                "new_account_last_four": next(iter(analysis.last_fours)) if len(analysis.last_fours) == 1 else None,
                "sign_default": analysis.sign_default, "sign": analysis.sign, "signed": analysis.signed, "mapping": analysis.mapping, "document_currency": analysis.document_currency}

    def import_pdf_transactions(self, document_id, digest, *, account_id=None, new_account=None, mapping=None, reading_id=None, tables=None, year=None,
                                date_format=None, sign=None, ticked=None, unticked=None):
        """Import the ticked rows of the PDF into an account, as one transaction: every check is made again inside it (FR-22, FR-23).
        new_account (institution, account_type, currency, display_name, last_four) is found or created in that same transaction (FR-14,
        plan P6), so a refusal or a failure leaves no account behind."""
        if account_id is None and new_account is None:
            raise ValueError("Choose the account these transactions belong to.")
        if account_id is not None and new_account is not None:
            raise ValueError("Choose an existing account or a new one, not both.")
        if reading_id is None:
            raise ValueError("Preview this document again before importing it.")
        import_id = uuid.uuid4().hex
        with self.store.connection() as db:
            # The write lock is taken before the checks, so a reading published meanwhile waits for this import (FR-22).
            db.execute("BEGIN IMMEDIATE")
            account = self.account_in(db, new_account["institution"], new_account["account_type"], new_account["currency"], new_account.get("display_name"),
                                      new_account.get("last_four")) if new_account else None
            state = self.pdf_state(db, document_id, digest, reading_id=reading_id, account_id=account_id, account=account, mapping=mapping, tables=tables, year=year,
                                   date_format=date_format, sign=sign, ticked=ticked, unticked=unticked)
            analysis, account, ticks, version = state["analysis"], state["account"], state["ticks"], state["version"]
            if analysis.blocked:
                raise ValueError(analysis.blocked)
            if analysis.required:
                raise ValueError(" ".join(REQUIRED[item] for item in analysis.required))
            chosen = [(row, fingerprint) for row, fingerprint in zip(state["parsed"], state["fingerprints"]) if ticks[row.key]]
            if not chosen:
                reason = "every row was rejected or left out" if analysis.rows else (analysis.issues[0].message if analysis.issues else "no transactions table was found")
                raise ValueError(f"Nothing to import: {reason}")
            known = {fingerprint: status for (_, fingerprint), status in zip(chosen, self.row_status(db, account, [item[1] for item in chosen], version["hash"]))}
            source = {"document_id": document_id, "blob_hash": version["hash"], "parse_run_id": reading_id, "source_key": "import:" + import_id}
            lines = []
            for row, _ in chosen:
                locator = {"document_id": document_id, "blob_hash": version["hash"], "reading_id": reading_id, "page": row.page, "table_id": row.table_id,
                           "row": row.row, **({"cell_ids": row.cell_ids} if row.cell_ids else {"word_ids": row.word_ids}), "line_ids": row.line_ids}
                if row.continued_from is not None:
                    locator["continued_from"] = row.continued_from
                lines.append({"posted_date": row.posted_date, "description": row.description, "amount_minor": row.amount_minor, "currency": row.currency,
                              "locator": locator})
            inserted, duplicates = self.insert_transactions(db, account, lines, "import", source, fingerprints=[fingerprint for _, fingerprint in chosen])
            sources = {}
            for status in known.values():
                if status["status"] != "new":
                    sources[status["text"]] = sources.get(status["text"], 0) + 1
            rejected_earlier = sum(1 for status in known.values() if status["status"] == "rejected_earlier")
            left_out = sum(1 for row in state["parsed"] if not ticks[row.key])
            used_sign = analysis.sign if analysis.signed else None
            selected = [table for table in analysis.tables if table.selected]
            record = {"kind": "pdf", "reading_id": reading_id, "tables": [{"id": table.id, "page": table.page, "linked_to": table.linked_to} for table in selected],
                      "mapping": analysis.mapping, "mappings": {table.id: table.columns for table in selected if table.linked_to is None}, "year": year, "date_format": date_format or "auto", "sign": used_sign,
                      "ticked": [row.key for row in state["parsed"] if ticks[row.key]], "unticked": [row.key for row in state["parsed"] if not ticks[row.key]], "left_out": left_out}
            issues = [asdict(issue) for issue in analysis.issues]
            db.execute("INSERT INTO transaction_imports VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (import_id, document_id, version["hash"], account["id"], json.dumps(record), analysis.counts["parsed"], len(inserted),
                        len(duplicates), analysis.counts["rejected"], json.dumps(issues), now()))
        return {"import_id": import_id, "account_id": account["id"], "account_name": account["display_name"], "inserted": len(inserted),
                "duplicates": len(duplicates), "rejected": analysis.counts["rejected"], "left_out": left_out, "rejected_earlier": rejected_earlier,
                "pages_without_rows": analysis.counts["pages_without_rows"], "issues": issues, "duplicate_sources": sources}

    # Review -------------------------------------------------------------------

    def review(self, record_type, record_id, status, note=""):
        """User review is the only path to 'verified'. Every change is recorded."""
        if record_type not in RECORD_TABLES:
            raise ValueError("Unknown financial record type.")
        if status not in ("verified", "rejected", "needs_review"):
            raise ValueError("Choose verify, reject or needs review.")
        table = RECORD_TABLES[record_type]
        with self.store.connection() as db:
            row = db.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone()
            if row is None:
                raise ValueError("Financial record not found.")
            db.execute(f"UPDATE {table} SET review_status=?,review_source='user',updated_at=? WHERE id=?", (status, now(), record_id))
            if record_type == "receipt":
                db.execute("UPDATE receipt_items SET review_status=? WHERE receipt_id=?", (status, record_id))
            if record_type == "statement" and status in ("verified", "rejected"):
                # A statement's extracted rows share its decision; rows the user reviewed individually keep theirs.
                db.execute("UPDATE transactions SET review_status=?,review_source='user',updated_at=? WHERE statement_id=? AND origin='extraction' "
                           "AND (review_status IN ('proposed','needs_review') OR review_source='automatic')", (status, now(), record_id))
            if record_type == "statement" and status == "needs_review":
                # Undo puts the rows back as they were: those the statement's decision cascaded (decided, with no review of their own)
                # wait for review again; a row you reviewed one by one keeps its decision.
                db.execute("UPDATE transactions SET review_status='needs_review',review_source=NULL,updated_at=? WHERE statement_id=? AND origin='extraction' "
                           "AND review_source='user' AND review_status IN ('verified','rejected') AND NOT EXISTS("
                           "SELECT 1 FROM review_events e WHERE e.record_type='transaction' AND e.record_id=transactions.id)", (now(), record_id))
            # The warnings a user counts a record despite stay on the record (undo restores them) and in its history.
            flagged = json.loads(row["validation_json"]) if "validation_json" in row.keys() else []
            if status == "verified" and flagged and not note:
                note = "Counted despite: " + " ".join(flagged)
            db.execute("INSERT INTO review_events(record_type,record_id,previous_status,new_status,note,created_at,actor) VALUES(?,?,?,?,?,?,?)",
                       (record_type, record_id, row["review_status"], status, note[:1000], now(), actor.current()))
        return {"record_type": record_type, "id": record_id, "review_status": status}

    def unmatched_minor(self, db, row):
        """The footer's "Not matched to an item" (FR-27): the receipt's own split rows that carry no item, less the tip's own row, which the
        Tip row shows. That row is found by dividing the receipt once more with the tip's category marked; no stored row changes."""
        found = db.execute("SELECT sum(amount_minor) FROM category_splits WHERE receipt_id=? AND transaction_id IS NULL AND receipt_item_id IS NULL",
                           (row["id"],)).fetchone()[0]
        if not found or not row["tip_minor"]:
            return found
        inputs = self.split_inputs(db, row["id"])
        if inputs is None:
            return found
        receipt, items, _, shared = inputs
        marked = self.shares(receipt, items, receipt["total_minor"], receipt["currency"], shared, tip_category=TIP_MARK)
        return found - sum(amount for index, category, amount in marked if index is None and category == TIP_MARK)

    @staticmethod
    def worked_out_tip(db, row):
        """The two printed lines and amounts a receipt's tip was worked out from, while the tip is still that: None when it was printed or is
        missing, or a correction of yours stands (the latest correction of the tip that isn't an undo back to the first value; docs/money.md
        "Corrections"), so Undo shows it again and a later reading keeps it hidden while the correction stands."""
        if not row["tip_worked_out_json"]:
            return None
        corrections = db.execute("SELECT previous,value,reason FROM record_corrections WHERE record_type='receipt' AND record_id=? AND field='tip' ORDER BY id",
                                 (row["id"],)).fetchall()
        if corrections and not (corrections[-1]["reason"] == UNDO_REASON and corrections[-1]["value"] == corrections[0]["previous"]):
            return None
        return json.loads(row["tip_worked_out_json"])

    def record(self, record_type, record_id):
        """One canonical record with its rows, evidence and review history."""
        if record_type not in RECORD_TABLES:
            raise ValueError("Unknown financial record type.")
        printed_rates = {}  # A bill or receipt line's unit price as printed (position to text), where it isn't a whole number of cents and no correction of yours replaced it.
        with self.store.connection() as db:
            row = db.execute(f"SELECT * FROM {RECORD_TABLES[record_type]} WHERE id=?", (record_id,)).fetchone()
            if row is None:
                raise ValueError("Financial record not found.")
            value = public_receipt(row) if record_type == "receipt" else dict(row)
            if record_type == "receipt":
                value.pop("total_from_lines", None)  # How the total was counted is the ledger's own (add_item), not a field of the record.
                worked = self.worked_out_tip(db, row)
                value.pop("tip_worked_out_json", None)
                value["tip_worked_out"] = worked is not None
                value["tip_note"] = (f"Worked out: {worked['total']['label']} {amount_text(worked['total_minor'], row['currency'])} "
                                     f"\u2212 {worked['bill']['label']} {amount_text(worked['bill_minor'], row['currency'])}") if worked else None
            if "validation_json" in value:
                value["issues"] = json.loads(value.pop("validation_json"))
            if "details_json" in value:  # Printed details (docs/documents.md "Typed extraction"): a receipt's for the kind it is read as now.
                stored = json.loads(value.pop("details_json") or "null")
                found = (stored or {}).get(row[kind_column(row)]) if record_type == "receipt" and stored is not None else stored
                value["details"] = shown_details(found, row["currency"])
            if "pending_details_json" in value:
                pending = json.loads(value.pop("pending_details_json") or "null")
                value["pending_details"] = {**pending, "details": shown_details(pending["details"], row["currency"])} if pending else None
            if record_type == "receipt":
                value["invoice"] = json.loads(value.pop("invoice_json") or "null")
                value["items"] = [dict(item) for item in db.execute("SELECT * FROM receipt_items WHERE receipt_id=? ORDER BY position", (record_id,))]
                for item in value["items"]:
                    item["details"] = shown_details(json.loads(item.pop("details_json") or "null"), row["currency"])
                    item["added"] = item.pop("added_key") is not None  # The key names the line inside this record only; the page gets whether you added it.
                # Each item's share of what was paid (its price with its part of tax and discounts), and the totals by category.
                shares = dict(db.execute("SELECT receipt_item_id,amount_minor FROM category_splits WHERE receipt_id=? AND transaction_id IS NULL "
                                         "AND receipt_item_id IS NOT NULL", (record_id,)).fetchall())
                bill = row["document_kind"] == "bill"
                found = None if bill else self.split_inputs(db, record_id)
                plan = self.tax_plan(found[0], found[1]) if found else None
                # 1 for each item that holds part of the tax: item_table's tax_included asks only whether its weight is nothing.
                basis = {entry["id"]: int(plan.included(index)) for index, entry in enumerate(found[1])} if found else {}
                carried = {found[1][index]["id"]: code for index, code in plan.codes.items()} if found else {}
                for item in value["items"]:
                    item["share_minor"] = shares.get(item["id"])
                    if not bill:
                        item["table"] = item_table(item, row, basis, row["currency"])
                        # "with B tax" for an item whose share holds a tax line's amount. Left out otherwise: the page says "with tax"
                        # when tax_included (specs/receipt-item-table FR-05), and the table of a receipt without tax lines is unchanged.
                        if item["table"]["tax_included"] and item["id"] in carried:
                            item["table"]["tax_note"] = f"with {carried[item['id']]} tax"
                    item["correctable"] = [{"field": "price", "label": "Price", "kind": "receipt_money",
                                            "value": money(abs(item["line_total_minor"]), row["currency"])["decimal"] if item["line_total_minor"] is not None else None}]
                    item["paid_set"] = item["paid_minor"] is not None  # Paid as you set it, not worked out (docs/money.md "Item categories and splits").
                    if not bill:  # A receipt's row in the table's order, its line total and Paid last (docs/money.md "Corrections").
                        unit = item["unit_price_minor"]
                        item["correctable"] = [{"field": "description", "label": "Item", "kind": "item_name", "value": item["description"]},
                                               {"field": "product_code", "label": "Code", "kind": "text", "value": item["product_code"]},
                                               {"field": "quantity", "label": "Qty", "kind": "text", "value": item["quantity"]},
                                               {"field": "unit_price", "label": "Unit price", "kind": "receipt_money",
                                                "value": money(abs(unit), row["currency"])["decimal"] if unit is not None else None},
                                               {**item["correctable"][0], "label": "Line total"},
                                               {"field": "tax_code", "label": "Tax code", "kind": "text", "value": item["tax_code"]}]
                        if row["total_minor"] is not None:  # Paid is a share of the total: the one you set, else the one worked out; blank means worked out.
                            paid = item["paid_minor"] if item["paid_set"] else item["share_minor"]
                            item["correctable"].append({"field": "paid", "label": "Paid", "kind": "receipt_money",
                                                        "hint": "Leave blank to have it worked out from the receipt.",
                                                        "value": money(abs(paid), row["currency"])["decimal"] if paid is not None else None})
                    text = ((item["details"] or {}).get("unit_price") or {}).get("text")
                    if text and not unit_price_correction_applies(db, record_id, item["position"]):
                        printed_rates[item["position"]] = text
                        if not bill:  # A receipt's row shows the rate as printed too (FR-158, plan P7.5).
                            item["table"]["unit_price"] = {"display": f"{text} {currency_code(row['currency'])}", "per": None}
                    if bill:  # A bill's lines: what each is and whose (docs/money.md "Bills and their lines").
                        # A rent bill's line takes a rent type (specs/bill-kinds FR-45), which sets its line kind.
                        kind = ({"field": "line_type", "label": "Type", "kind": "choice", "value": item["line_type"], "options": list(RENT_LINE_TYPES)}
                                if row["bill_kind"] == "rent" else
                                {"field": "line_kind", "label": "Type", "kind": "choice", "value": item["line_kind"], "options": list(LINE_KINDS)})
                        item["correctable"] += [kind, {"field": "member_id", "label": "Person", "kind": "member", "value": item["member_id"]}]
                if bill:
                    # Subscription lines inside a bill aren't recurring payments of their own; the Bills page lists them under it.
                    value["includes"] = [item["description"] for item in value["items"] if item["line_kind"] == "subscription" and item["review_status"] != "rejected"]
                    share = db.execute("SELECT share_minor,total_minor,people_json,member_id FROM record_shares WHERE record_type='receipt' AND record_id=?",
                                       (record_id,)).fetchone()
                    value["share"] = {**dict(share), "people": json.loads(share["people_json"])} if share else None
                    value["share_request"] = (dict(db.execute("SELECT mode,requested_at FROM share_requests WHERE receipt_id=?", (record_id,)).fetchone() or {})
                                              or None)
                    holders = {item["line_holder"] for item in value["items"] if item["line_holder"]}
                    # Lines for more than one person: the family can share it by line (docs/family.md "Sharing a bill by line").
                    value["shareable_by_line"] = len(holders) > 1 or len({item["member_id"] for item in value["items"] if item["member_id"]}) > 1
                value["unmatched_minor"] = self.unmatched_minor(db, row)
                value["category_column"] = self.category_column(db, row)
                printed_total = row["printed_total_minor"] if row["printed_total_minor"] is not None else row["total_minor"]  # Before gift cards.
                value["totals_mismatch"] = (row["subtotal_minor"] is not None and printed_total is not None
                                             and abs(self.net_subtotal(row, found[0]["charges"] if found else 0) + (row["tax_minor"] or 0) + (row["tip_minor"] or 0) - printed_total) > 1)
                # The order-wide discount as the footer shows it, money off: −8.99 on a sale (docs/money.md "Order discounts and order numbers").
                value["discount_shown_minor"] = -row["discount_minor"] if row["discount_minor"] else None
                value["splits"] = [dict(split) for split in db.execute(
                    "SELECT category,sum(amount_minor) AS amount_minor FROM category_splits WHERE receipt_id=? AND transaction_id IS NULL "
                    "GROUP BY 1 ORDER BY 2 DESC,1", (record_id,))]
                value["rewards"] = []
                for reward in db.execute("SELECT * FROM receipt_rewards WHERE receipt_id=? ORDER BY position", (record_id,)):
                    reward = dict(reward)
                    reward["line_ids"] = json.loads(reward.pop("locator_json")).get("line_ids", [])
                    value["rewards"].append(reward)
                # The per-code tax lines the receipt printed, in printed order. Stored as magnitudes; the receipt's tax gives the sign.
                direction = -1 if (row["tax_minor"] or 0) < 0 else 1
                value["tax_lines"] = []
                for line in db.execute("SELECT * FROM receipt_tax_lines WHERE receipt_id=? AND removed=0 ORDER BY position", (record_id,)):
                    line = dict(line)
                    line["line_ids"] = json.loads(line.pop("locator_json")).get("line_ids", [])
                    line["ref"] = tax_ref(line)
                    line.pop("read_key")
                    line["added"] = line.pop("added_key") is not None
                    line["covers"] = json.loads(line.pop("covers_json") or "null")
                    for internal in ("read_json", "removed"):
                        line.pop(internal)
                    line["correctable"] = [{"field": name, "label": label, "kind": "receipt_money" if column.endswith("_minor") else "text",
                                            "value": tax_text(name, line[column], row["currency"])}
                                           for name, (column, label) in TAX_FIELDS.items()]
                    line["rate_display"] = rate_display(line["rate_text"])
                    for column in ("taxable_minor", "amount_minor"):
                        line[column] = None if line[column] is None else direction * line[column]
                    value["tax_lines"].append(line)
                # Whether the tax lines set the shares, and what to tell the reader about them. Worked out on every read, never stored,
                # so correcting Tax adds or clears them (docs/money.md "Item categories and splits").
                value["tax_marks"] = tax_marks(item for item in value["items"] if item["review_status"] != "rejected")
                value["tax_coverage_set"] = bool(value["tax_lines"]) and all(line["covers"] is not None for line in value["tax_lines"])
                value["tax_held"] = []
                held = (stored or {}).get(TAX_STATE, {}).get("held", [])
                if held:
                    for cid in held:
                        change = db.execute("SELECT field,value FROM record_corrections WHERE id=?", (cid,)).fetchone()
                        if change and change["field"].startswith("tax_line:"):
                            prefix = tax_held_prefix(change["field"], change["value"])
                            value["tax_held"].extend({"id": cid, "reason": issue} for issue in value["issues"] if issue.startswith(prefix))
                    latest = self.latest_coverage(db, record_id)
                    if latest and latest["id"] in held:
                        value["tax_held"].extend({"id": latest["id"], "reason": issue}
                                                 for issue in value["issues"] if issue.startswith(COVERAGE_HELD))
                value["tax_lines_used"] = bool(plan and plan.by_code)
                value["tax_issues"] = list(plan.issues) if plan else []
                if row["tax_source"] == "legend" and row["tax_legend_json"] is None and db.execute(
                        "SELECT 1 FROM record_corrections WHERE record_type='receipt_item' AND record_id=? AND field GLOB 'tax_code:*'",
                        (record_id,)).fetchone():
                    value["tax_issues"].append("This reading lacks the tax legend. Tax code changes leave taxable items unchanged until you read the receipt again.")
                value["issues"] = [*(value.get("issues") or []), *(issue for issue in value["tax_issues"] if issue not in (value.get("issues") or []))]
                # Sale or return, as a correction sets it, and the tag the page shows (docs/money.md "Returns").
                value["direction"] = self.effective_receipt_direction(db, row)
                value["sale_label"] = sale_label(row["total_minor"], [item["line_total_minor"] for item in value["items"]])
                # Printed total, gift cards and what was paid, worked out here ("Total 8.55 · Gift card −5.00 · Paid 3.55").
                printed = row["printed_total_minor"] if row["printed_total_minor"] is not None else (abs(row["total_minor"]) if row["total_minor"] is not None else None)
                sign = -1 if value["direction"] == "return" else 1
                value["printed_total"] = money(sign * printed, row["currency"]) if printed is not None else None
                value["amount_paid"] = money(row["total_minor"], row["currency"]) if row["total_minor"] is not None else None
                value["tenders"] = [{**tender, "label": TENDER_LABELS.get(tender.get("tender_type"), "Payment"),
                                     "amount": money(tender["minor"], row["currency"]) if tender.get("minor") is not None else None,
                                     # What a gift card takes off the total, for its row under Total (receipt.js paidRows).
                                     "deduction": money(-abs(tender["minor"]), row["currency"])
                                     if tender.get("tender_type") == "gift_card" and tender.get("minor") is not None else None}
                                    for tender in self.current_details(row).get("tenders", [])]
                value["reconciled"] = db.execute("SELECT 1 FROM transaction_receipt_links l JOIN transactions t ON t.id=l.transaction_id WHERE l.receipt_id=? "
                                                 "AND l.review_status<>'rejected' AND t.review_status<>'rejected'", (record_id,)).fetchone() is not None
            if record_type == "transaction":
                value["splits"] = [dict(split) for split in db.execute(
                    f"SELECT s.category,sum(s.amount_minor) AS amount_minor FROM transactions t JOIN category_splits s ON {CHARGE_SPLITS} "
                    "WHERE t.id=? GROUP BY 1 ORDER BY 2 DESC,1", (record_id,))]
            if record_type == "statement":
                value["transactions"] = [dict(item) for item in db.execute("SELECT * FROM transactions WHERE statement_id=? ORDER BY posted_date,id", (record_id,))]
                value["account_confirmed"] = self.account_confirmed(db, row["account_id"])
                if not value["account_confirmed"]:
                    name = db.execute("SELECT display_name FROM accounts WHERE id=?", (row["account_id"],)).fetchone()[0]
                    value["account_note"] = f"New account: {name} — added to Accounts when you confirm this statement."
            if record_type == "income_record":
                value["lines"] = []
                for line in db.execute("SELECT * FROM income_lines WHERE income_record_id=? ORDER BY position", (record_id,)):
                    line = dict(line)
                    line["details"] = shown_details(json.loads(line.pop("details_json") or "null"), row["currency"])
                    source = json.loads(line.pop("locator_json"))
                    line["line_ids"] = source.get("line_ids", [])
                    line["cell_evidence"] = source.get("cells", {})
                    line["added"] = line.pop("added_key") is not None  # As a receipt's item: the key is the ledger's, the page gets whether you added it.
                    line["correctable"] = [{"field": field, "label": label, "kind": "money",
                                            "value": money(line[column], row["currency"])["decimal"] if line[column] is not None else None}
                                           for field, label, column in (("current", "This period", "current_minor"),
                                                                        ("ytd", "Year to date", "ytd_minor"))]
                    value["lines"].append(line)
            for key in ("merchant_id", "provider_merchant_id", "payer_merchant_id"):
                if value.get(key):
                    value["merchant"] = db.execute("SELECT canonical_name FROM merchants WHERE id=?", (value[key],)).fetchone()[0]
            if value.get("account_id"):
                value["account"] = db.execute("SELECT display_name FROM accounts WHERE id=?", (value["account_id"],)).fetchone()[0]
            if record_type in ("transaction", "receipt", "income_record"):
                value["links"] = self.links(db, record_type, record_id)
            # What the Correct form offers, with the text a correction takes (docs/money.md "Corrections").
            value["correctable"] = self.correctable(db, record_type, row)
            for line in value.get("transactions", [])[:500]:
                line["correctable"] = self.correctable(db, "transaction", line)
            if record_type in CORRECTABLE or record_type == "transaction":
                value["corrections"] = self.corrections(db, record_type, record_id)
                # Changes the family made to this record, each of which this person can reject (finance/family_corrections.py).
                value["family_corrections"] = [dict(row) for row in db.execute(
                    "SELECT key,field,value,previous,actor,status,created_at FROM family_corrections WHERE direction='received' AND record_type=? "
                    "AND record_id=? ORDER BY created_at", (record_type, record_id))]
            # The document's own arithmetic checks, worked out here with the functions their traces run (FR-19).
            from .document_traces import checks
            value["checks"] = checks(db, record_type, row)
            if record_type == "receipt":
                # "Total 8.55 · Gift card −5.00 · Paid 3.55" (FR-09): Paid is the amount-paid check's figure. counted: whether
                # what the receipt counts is that amount (a receipt reviewed before its gift card was read counts its total).
                paid = next((check for check in value["checks"] if check["name"] == "paid"), None)
                gifts = sum(abs(tender["minor"]) for tender in self.current_details(row).get("tenders", [])
                            if tender.get("tender_type") == "gift_card" and tender.get("minor"))
                value["paid_summary"] = {"total": value.get("printed_total"), "gift_cards": money(-gifts, row["currency"]), "paid": paid["figure"],
                                         "counted": row["total_minor"] == paid["figure"]["minor"]} if paid else None
                value["bill_summary"] = self.bill_summary(db, row, value["items"], value["checks"], value.get("issues") or [])
        # Source lines per row, so every item or transaction can be found in the transcription.
        for key, kind in (("items", "receipt_item"), ("transactions", "transaction")):
            for row in value.get(key, [])[:500]:
                evidence = self.evidence(kind, row["id"])
                row["line_ids"] = [line for entry in evidence for line in entry["locator"].get("line_ids", [])]
                row["cell_evidence"] = {name: cell for entry in evidence for name, cell in entry["locator"].get("cells", {}).items()}
                if kind == "transaction":  # The balance a statement prints after a row read from its columns (docs/documents.md "Statement rows from the printed columns").
                    row["balance_minor"] = next((entry["locator"]["balance_minor"] for entry in evidence
                                                 if isinstance(entry["locator"].get("balance_minor"), int)), None)
        # Exact display strings: the browser never does money arithmetic.
        for row in [value, *([value["invoice"]] if value.get("invoice") else []), *value.get("items", []), *value.get("transactions", []), *value.get("lines", []), *value.get("splits", []), *value.get("tax_lines", [])]:
            row["display"] = {key: format_minor(amount, value["currency"]) for key, amount in row.items()
                              if key.endswith("_minor") and isinstance(amount, int)}
        for item in value.get("items", []):  # FR-110: a rate printed with more decimals than cents shows as printed, from the server (the page does no money work).
            if item["position"] in printed_rates:
                item["display"]["unit_price_minor"] = printed_rates[item["position"]]
        if record_type == "income_record":  # Gross to net, grouped with subtotals (finance/paystub.py).
            value["breakdown"] = paystub.with_display(paystub.breakdown(value, value["lines"]), value["currency"])
            # Taxes and deductions the stub doesn't print as totals are shown from the breakdown's subtotals; the record keeps
            # them empty, so a correction or a reading that finds a printed total still wins.
            subtotals = {group["group"]: group["current_minor"] for group in value["breakdown"]["groups"]}
            value["worked_out"] = []
            for field, groups in (("taxes_minor", ("tax",)), ("deductions_minor", ("pre_tax",))):
                present = [subtotals[group] for group in groups if group in subtotals]
                if value[field] is None and present and None not in present:
                    value["display"][field] = format_minor(sum(present), value["currency"])
                    value["worked_out"].append(field)
            # Shown only, never stored: everything taken from gross pay (taxes and all deductions).
            for field, groups in (("total_deductions_minor", ("tax", "pre_tax", "post_tax")),):
                present = [subtotals[group] for group in groups if group in subtotals]
                if present and None not in present:
                    value["display"][field] = format_minor(sum(present), value["currency"])
                    value["worked_out"].append(field)
        value["evidence"] = self.evidence(record_type, record_id)
        value["review_history"] = self.review_history(record_type, record_id)
        return value

    def set_category(self, transaction_id, category):
        """The user's own category for one transaction. Clearing it hands the row back to the user's rules."""
        category = category_name(category) if category else None
        with self.store.connection() as db:
            before = db.execute("SELECT category FROM transactions WHERE id=?", (transaction_id,)).fetchone()
            if before is None:
                raise ValueError("Transaction not found.")
            db.execute("UPDATE transactions SET category=?,category_source=?,category_rule_id=NULL,updated_at=? WHERE id=?",
                       (category, "user" if category else None, now(), transaction_id))
            if category is None:
                self.apply_rules(db, [transaction_id])
            row = db.execute("SELECT category,category_source FROM transactions WHERE id=?", (transaction_id,)).fetchone()
            if row["category"] != before["category"]:  # Kept with who changed it (provenance "override").
                db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,actor,created_at) VALUES('transaction',?,'category',?,?,?,?)",
                           (transaction_id, row["category"], before["category"], actor.current(), now()))
        return {"id": transaction_id, "category": row["category"], "category_source": row["category_source"]}

    def correct_transaction(self, transaction_id, changes, reason=None):
        """Set a transaction's date, amount, direction, merchant or type when the import or the reading got it wrong. Kept
        with the value it replaced, the person and an optional reason (record_corrections), and applied again when its
        statement is read again (reapply_transaction_corrections). The review state is unchanged."""
        unknown = set(changes) - set(TRANSACTION_CORRECTABLE)
        if not changes or unknown:
            raise ValueError("Choose fields a transaction allows: " + ", ".join(field.replace("_", " ") for field in TRANSACTION_CORRECTABLE) + ".")
        with self.store.connection() as db:
            ids = self._apply_transaction_correction(db, transaction_id, changes, reason)
        return {**self.record("transaction", transaction_id), "correction_ids": ids}

    def _apply_transaction_correction(self, db, transaction_id, changes, reason):
        """Write a transaction's corrected fields and their history rows; returns the rows' ids."""
        if db.execute("SELECT 1 FROM transactions WHERE id=?", (transaction_id,)).fetchone() is None:
            raise ValueError("Transaction not found.")
        ids = []
        for field, text in changes.items():
            row = db.execute("SELECT * FROM transactions WHERE id=?", (transaction_id,)).fetchone()
            if row["replaced_by"] is not None:
                raise ValueError("Its statement or import line replaced this entry; correct that line instead.")
            value, stored = self._transaction_value(db, row, field, text)
            db.execute(f"UPDATE transactions SET {TRANSACTION_CORRECTABLE[field][0]}=?,updated_at=? WHERE id=?", (value, now(), transaction_id))
            ids.append(db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,reason,actor,created_at) VALUES('transaction',?,?,?,?,?,?,?)",
                                  (transaction_id, field, stored, self._transaction_text(db, row, field), clean_reason(reason), actor.current(), now())).lastrowid)
        return ids

    def _transaction_value(self, db, row, field, text):
        """(column value, stored text) for one corrected transaction field, keeping what the other fields say."""
        kind = TRANSACTION_CORRECTABLE[field][1]
        text = " ".join(str(text or "").split())
        if kind == "amount":
            minor = to_minor(text, row["currency"])
            if minor <= 0:
                raise ValueError("Enter the amount as a positive number; its direction is corrected separately.")
            return (-minor if row["amount_minor"] < 0 else minor), money(minor, row["currency"])["decimal"]
        if kind == "direction":
            if text not in ("out", "in"):
                raise ValueError("Choose money out or money in.")
            return (-abs(row["amount_minor"]) if text == "out" else abs(row["amount_minor"])), text
        if kind == "type":
            if text not in TRANSACTION_TYPES:
                raise ValueError("Choose a type: " + ", ".join(TRANSACTION_TYPES) + ".")
            return text, text
        return self._correction_value(db, kind, field, text, currency=row["currency"])

    def _transaction_text(self, db, row, field):
        """A transaction field as it read before a correction."""
        if field == "amount":
            return money(abs(row["amount_minor"]), row["currency"])["decimal"]
        if field == "direction":
            return "out" if row["amount_minor"] < 0 else "in"
        if field == "merchant":
            return self._merchant_name(db, row["merchant_id"]) or row["description_raw"]
        return row[TRANSACTION_CORRECTABLE[field][0]]

    def reapply_transaction_corrections(self, db, transaction_ids):
        """A re-read statement rewrites its lines' text and type: put back what a person corrected, in the order corrected."""
        for transaction_id in transaction_ids:
            for field, text in db.execute("SELECT field,value FROM record_corrections WHERE record_type='transaction' AND record_id=? AND field<>'category' "
                                          "ORDER BY id", (transaction_id,)).fetchall():
                row = db.execute("SELECT * FROM transactions WHERE id=?", (transaction_id,)).fetchone()
                value, _ = self._transaction_value(db, row, field, text)
                db.execute(f"UPDATE transactions SET {TRANSACTION_CORRECTABLE[field][0]}=? WHERE id=?", (value, transaction_id))

    # Category rules -------------------------------------------------------------
    # Rules are the user's own decisions written once: "anything from COSTCO is groceries".
    # A category set by hand on a transaction always wins over every rule.

    def rules(self):
        with self.store.connection() as db:
            rows = db.execute("SELECT r.*,a.display_name AS account,(SELECT count(*) FROM transactions t WHERE t.category_rule_id=r.id) AS transactions "
                              "FROM category_rules r LEFT JOIN accounts a ON a.id=r.account_id ORDER BY r.category,r.pattern").fetchall()
        return [dict(row) for row in rows]

    def _rule_values(self, db, pattern, category, account_id):
        key = normalize_name(pattern)
        if not key:
            raise ValueError("Enter merchant or description words the rule should match, such as COSTCO.")
        if account_id is not None and db.execute("SELECT 1 FROM accounts WHERE id=?", (account_id,)).fetchone() is None:
            raise ValueError("Account not found.")
        return key, category_name(category), account_id

    def add_rule(self, pattern, category, account_id=None):
        with self.store.connection() as db:
            values = self._rule_values(db, pattern, category, account_id)
            if db.execute("SELECT 1 FROM category_rules WHERE pattern=? AND coalesce(account_id,0)=coalesce(?,0)", (values[0], account_id)).fetchone():
                raise ValueError("A rule for these words already exists. Change that rule instead.")
            rule_id = db.execute("INSERT INTO category_rules(pattern,category,account_id,created_at,updated_at) VALUES(?,?,?,?,?)",
                                 (*values, now(), now())).lastrowid
            changed = self.apply_rules(db)
        return {**self.rule(rule_id), "changed": changed}

    def update_rule(self, rule_id, pattern, category, account_id=None):
        with self.store.connection() as db:
            values = self._rule_values(db, pattern, category, account_id)
            if db.execute("SELECT 1 FROM category_rules WHERE pattern=? AND coalesce(account_id,0)=coalesce(?,0) AND id<>?", (values[0], account_id, rule_id)).fetchone():
                raise ValueError("Another rule already uses these words.")
            if db.execute("UPDATE category_rules SET pattern=?,category=?,account_id=?,updated_at=? WHERE id=?", (*values, now(), rule_id)).rowcount == 0:
                raise ValueError("Rule not found.")
            changed = self.apply_rules(db)
        return {**self.rule(rule_id), "changed": changed}

    def delete_rule(self, rule_id):
        """Remove a rule. Its transactions go to the next matching rule, or back to uncategorized."""
        with self.store.connection() as db:
            if db.execute("DELETE FROM category_rules WHERE id=?", (rule_id,)).rowcount == 0:
                raise ValueError("Rule not found.")
            changed = self.apply_rules(db)
        return {"id": rule_id, "deleted": True, "changed": changed}

    def rule(self, rule_id):
        found = [rule for rule in self.rules() if rule["id"] == rule_id]
        if not found:
            raise ValueError("Rule not found.")
        return found[0]

    def apply_rules(self, db, transaction_ids=None):
        """Give every rule-managed or uncategorized transaction its best rule's category. Returns rows changed.
        The most specific rule wins: the most pattern words, then the newest."""
        rules = sorted(((set(row["pattern"].split()), row) for row in db.execute("SELECT * FROM category_rules")),
                       key=lambda item: (len(item[0]), item[1]["id"]), reverse=True)
        clause, params = "(t.category_source IS NULL OR t.category_source='rule')", []
        if transaction_ids is not None:
            ids = sorted(set(transaction_ids))
            if not ids:
                return 0
            clause += f" AND t.id IN ({','.join('?' * len(ids))})"
            params = ids
        changed = 0
        for row in db.execute("SELECT t.id,t.account_id,t.description_raw,t.category,t.category_rule_id,m.canonical_name FROM transactions t "
                              f"LEFT JOIN merchants m ON m.id=t.merchant_id WHERE {clause}", params).fetchall():
            words = set(normalize_name(f"{row['description_raw']} {row['canonical_name'] or ''}").split())
            match = next((rule for pattern, rule in rules if pattern <= words and rule["account_id"] in (None, row["account_id"])), None)
            target = (match["category"], "rule", match["id"]) if match else (None, None, None)
            if (row["category"], row["category_rule_id"]) != (target[0], target[2]):
                db.execute("UPDATE transactions SET category=?,category_source=?,category_rule_id=?,updated_at=? WHERE id=?", (*target, now(), row["id"]))
                changed += 1
        return changed

    # Budgets ------------------------------------------------------------------

    def budgets(self):
        with self.store.connection() as db:
            rows = db.execute("SELECT * FROM budgets ORDER BY currency,category").fetchall()
        return [{**dict(row), "amount": money(row["amount_minor"], row["currency"])} for row in rows]

    def set_budget(self, category, currency, amount):
        """A monthly budget for one category and currency; setting it again changes the amount."""
        category, currency = category_name(category), currency_code(currency)
        amount_minor = to_minor(amount, currency)
        if amount_minor <= 0:
            raise ValueError("A budget must be more than zero.")
        with self.store.connection() as db:
            before = db.execute("SELECT amount_minor FROM budgets WHERE category=? AND currency=?", (category, currency)).fetchone()
            db.execute("INSERT INTO budgets(category,currency,amount_minor,created_at,updated_at) VALUES(?,?,?,?,?) "
                       "ON CONFLICT(category,currency) DO UPDATE SET amount_minor=excluded.amount_minor,updated_at=excluded.updated_at",
                       (category, currency, amount_minor, now(), now()))
            row = db.execute("SELECT * FROM budgets WHERE category=? AND currency=?", (category, currency)).fetchone()
            if before is None or before[0] != amount_minor:
                self.budget_change(db, row["id"], category, currency, before[0] if before else None, amount_minor)
        return {**dict(row), "amount": money(row["amount_minor"], row["currency"])}

    def delete_budget(self, budget_id):
        with self.store.connection() as db:
            row = db.execute("SELECT * FROM budgets WHERE id=?", (budget_id,)).fetchone()
            if row is None:
                raise ValueError("Budget not found.")
            db.execute("DELETE FROM budgets WHERE id=?", (budget_id,))
            self.budget_change(db, budget_id, row["category"], row["currency"], row["amount_minor"], None)
        return {"id": budget_id, "deleted": True}

    @staticmethod
    def budget_change(db, budget_id, category, currency, previous, amount):
        """A budget's history (budget_changes): from what to what (None: not set), who, when."""
        db.execute("INSERT INTO budget_changes(budget_id,category,currency,previous_minor,amount_minor,actor,created_at) VALUES(?,?,?,?,?,?,?)",
                   (budget_id, category, currency, previous, amount, actor.current(), now()))

    def budget_history(self, category, currency):
        with self.store.connection() as db:
            rows = db.execute("SELECT * FROM budget_changes WHERE category=? AND currency=? ORDER BY id DESC", (category_name(category), currency_code(currency)))
            return [{**dict(row), **{key: money(row[f"{key}_minor"], row["currency"]) if row[f"{key}_minor"] is not None else None
                                     for key in ("previous", "amount")}} for row in rows]

    def review_history(self, record_type, record_id):
        with self.store.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM review_events WHERE record_type=? AND record_id=? ORDER BY id", (record_type, record_id))]


    # Summaries and links ------------------------------------------------------

    def summaries(self, db, record_type, ids):
        """Compact display summaries keyed by record ID, fetched in bounded batches."""
        ids, found = sorted(set(ids)), {}
        for start in range(0, len(ids), SUMMARY_CHUNK):
            chunk = ids[start:start + SUMMARY_CHUNK]
            query = SUMMARY_QUERIES[record_type].format(ids=",".join("?" * len(chunk)))
            for row in db.execute(query, chunk):
                found[row["id"]] = row
        documents = {row["id"]: row["relative_path"] for row in self._documents(db, [row["document_id"] for row in found.values() if row["document_id"]])}
        return {key: {**dict(row), "record_type": record_type,
                      "amount": money(row["amount_minor"], row["currency"]) if row["amount_minor"] is not None else None,
                      "document_path": documents.get(row["document_id"])} for key, row in found.items()}

    @staticmethod
    def _documents(db, ids):
        ids = sorted(set(ids))
        for start in range(0, len(ids), SUMMARY_CHUNK):
            chunk = ids[start:start + SUMMARY_CHUNK]
            yield from db.execute(f"SELECT id,relative_path FROM occurrences WHERE id IN ({','.join('?' * len(chunk))})", chunk)

    def links(self, db, record_type, record_id):
        """Reconciliation links touching one transaction or receipt, each with its counterpart's summary."""
        rows = []
        if record_type == "transaction":
            rows += [(dict(row), "receipt", row["receipt_id"]) for row in db.execute(
                "SELECT 'receipt' AS kind,* FROM transaction_receipt_links WHERE transaction_id=? AND review_status<>'rejected'", (record_id,))]
            rows += [(dict(row), "transaction", row["to_transaction_id"] if row["from_transaction_id"] == record_id else row["from_transaction_id"])
                     for row in db.execute("SELECT link_type AS kind,* FROM transaction_links WHERE ? IN (from_transaction_id,to_transaction_id) "
                                           "AND review_status<>'rejected'", (record_id,))]
            rows += [(dict(row), "income_record", row["income_record_id"]) for row in db.execute(
                "SELECT 'income' AS kind,* FROM transaction_income_links WHERE transaction_id=? AND review_status<>'rejected'", (record_id,))]
        elif record_type == "receipt":
            rows += [(dict(row), "transaction", row["transaction_id"]) for row in db.execute(
                "SELECT 'receipt' AS kind,* FROM transaction_receipt_links WHERE receipt_id=? AND review_status<>'rejected'", (record_id,))]
        elif record_type == "income_record":  # The deposit that paid a pay stub (docs/money.md "Money in and paystubs").
            rows += [(dict(row), "transaction", row["transaction_id"]) for row in db.execute(
                "SELECT 'income' AS kind,* FROM transaction_income_links WHERE income_record_id=? AND review_status<>'rejected'", (record_id,))]
        counterparts = {kind: self.summaries(db, kind, [other for _, row_kind, other in rows if row_kind == kind])
                        for kind in ("receipt", "transaction", "income_record")}
        return [{"kind": link["kind"], "id": link["id"], "review_status": link["review_status"], "match_score": link["match_score"],
                 "match_signals": link["match_method"].split("+"), "counterpart": counterparts[kind].get(other)} for link, kind, other in rows]

    # User corrections ---------------------------------------------------------

    def _correction_value(self, db, kind, field, text, stored=False, currency=None):
        """Validate one entered value; returns (column value, stored text). stored re-applies a saved correction,
        which may name a category retired since (LEGACY_CATEGORIES) until the re-sort replaces it. A money value is in
        the record's currency, stored as its exact decimal text."""
        if kind == "document_kind":
            value = str(text or "").strip().lower()
            if value not in ("receipt", "bill"):
                raise ValueError("Choose purchase or bill.")
            return value, value
        if text is None:
            return None, None
        text = " ".join(str(text).split())
        if kind == "sale_type":
            if text.lower() not in ("sale", "return"):
                raise ValueError("Choose sale or return.")
            return text.lower(), text.lower()
        if kind in ("money", "receipt_money"):
            minor = to_minor(text, currency)
            if kind == "receipt_money" and minor < 0:
                raise ValueError("Enter a positive amount; sale or return sets its direction.")
            return minor, money(minor, currency)["decimal"]
        if kind == "pay_frequency":
            if text not in ("12", "24", "26", "52"):
                raise ValueError("Choose monthly, twice a month, every two weeks or weekly.")
            return int(text), text
        if kind == "work_state":
            state = text.upper()
            if state not in US_STATES:
                raise ValueError("Enter a two-letter US state code.")
            return state, state
        if kind == "date":
            try:
                if len(text) != 10:
                    raise ValueError
                date.fromisoformat(text)
            except ValueError:
                raise ValueError(f"Enter the {field.replace('_', ' ')} as a full date (YYYY-MM-DD).") from None
            return text, text
        if kind == "category":
            value = receipt_category(text, legacy=stored)
            return value, value
        if kind == "text":
            if len(text) > 60:
                raise ValueError(f"Keep the {field.replace('_', ' ')} to 60 characters or fewer.")
            return text or None, text or None
        if not text or len(text) > 120:
            raise ValueError("Enter a business name of up to 120 characters.")
        merchant = self.merchant(db, text)
        if merchant is None:
            raise ValueError("Enter a business name with letters or digits.")
        return merchant, text

    def correct(self, record_type, record_id, changes, reason=None):
        """Set fields the document did not print or the model misread. Kept with the model's value in history, with the
        person (core/actor.py) and an optional reason; the record's review state is unchanged, and issues about the
        corrected fields are resolved."""
        if not CORRECTABLE.get(record_type):
            raise ValueError("This kind of record cannot be corrected here.")
        with self.store.connection() as db:
            row = db.execute(f"SELECT * FROM {RECORD_TABLES[record_type]} WHERE id=?", (record_id,)).fetchone()
            if row is None:
                raise ValueError("Financial record not found.")
            fields = fields_for(record_type, row)
            details = self.detail_fields(row) if record_type == "receipt" else {}
            if not changes or set(changes) - set(fields) - set(details):
                raise ValueError("Choose fields this record allows: " + ", ".join(field.replace("_", " ") for field in fields) + ".")
            ids = self._apply_correction(db, record_type, record_id, changes, reason)
            if record_type == "receipt" and any(field in PAID_FIELDS or field.startswith("detail:") for field in changes):
                self.refresh_paid(db, record_id)  # Its notes are in place before the automatic check below.
            table = RECORD_TABLES[record_type]
            row = db.execute(f"SELECT validation_json,review_status,review_source FROM {table} WHERE id=?", (record_id,)).fetchone()
            if not json.loads(row["validation_json"]) and row["review_status"] == "needs_review" and row["review_source"] != "user":
                # A statement into an account that waits for Confirm waits too: a correction doesn't skip it (FR-04).
                waits = record_type == "statement" and not self.account_confirmed(db, db.execute("SELECT account_id FROM statements WHERE id=?", (record_id,)).fetchone()[0])
                promoted = "proposed" if waits else "verified"
                db.execute(f"UPDATE {table} SET review_status=?,review_source=? WHERE id=?", (promoted, None if waits else "automatic", record_id))
                db.execute("INSERT INTO review_events(record_type,record_id,previous_status,new_status,note,created_at) VALUES(?,?,'needs_review',?,?,?)",
                           (record_type, record_id, promoted, AUTO_VERIFIED_NOTE, now()))
        # The new history rows, so the change can be undone (undo_corrections).
        return {**self.record(record_type, record_id), "correction_ids": ids}

    def _apply_correction(self, db, record_type, record_id, changes, reason):
        """Write a record's corrected fields and their history rows; returns the rows' ids. Issues about the corrected
        fields are resolved; the review state is left to the caller."""
        table = RECORD_TABLES[record_type]
        row = db.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone()
        if row is None:
            raise ValueError("Financial record not found.")
        fields = fields_for(record_type, row)
        details = self.detail_fields(row) if record_type == "receipt" else {}
        issues, ids = json.loads(row["validation_json"]), []
        for field, text in sorted(changes.items(), key=lambda pair: pair[0] == "direction"):
            if field.startswith("detail:"):  # A printed detail (docs/money.md "Corrections"), kept as its text.
                kind, label = details.get(field) or ("money" if field.endswith(".amount") else "decimal_text", self.detail_label(field))
                text = " ".join(str(text).split()) if text is not None else None
                previous = self._set_detail(db, record_id, field, text, row["currency"])
                stored = money(abs(to_minor(text, row["currency"])), row["currency"])["decimal"] if text is not None and kind == "money" else text
                resolved = [issue for issue in issues if issue.startswith(label)]
                issues = [issue for issue in issues if not issue.startswith(label)]
                ids.append(db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,resolved_issues_json,reason,actor,created_at) "
                                      "VALUES(?,?,?,?,?,?,?,?,?)", (record_type, record_id, field, stored, previous, json.dumps(resolved),
                                                                    clean_reason(reason), actor.current(), now())).lastrowid)
                continue
            column, kind, label = fields[field]
            value, stored = self._correction_value(db, kind, field, text, currency=row["currency"])
            current = db.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone()
            if kind == "receipt_money" and value is not None:
                value *= -1 if self.effective_receipt_direction(db, current) == "return" else 1
            previous = self._field_text(db, current, kind, column)
            resolved = [issue for issue in issues if issue.startswith(label)]
            issues = [issue for issue in issues if not issue.startswith(label)]
            if kind == "sale_type":
                self.set_receipt_direction(db, record_id, value)
            elif record_type == "receipt" and field == "total" and current["printed_total_minor"] is not None:
                # The printed total of a receipt paid partly by gift card; refresh_paid works out what was paid from it.
                db.execute("UPDATE receipts SET printed_total_minor=?,total_minor=CASE WHEN ? IS NULL THEN NULL ELSE total_minor END,updated_at=? WHERE id=?",
                           (abs(value) if value is not None else None, value, now(), record_id))
            else:
                db.execute(f"UPDATE {table} SET {column}=?,updated_at=? WHERE id=?", (value, now(), record_id))
            ids.append(db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,resolved_issues_json,reason,actor,created_at) "
                                  "VALUES(?,?,?,?,?,?,?,?,?)", (record_type, record_id, field, stored, previous, json.dumps(resolved),
                                                                clean_reason(reason), actor.current(), now())).lastrowid)
        db.execute(f"UPDATE {table} SET validation_json=? WHERE id=?", (json.dumps(issues), record_id))
        if record_type == "receipt" and receipt_category(changes.get("category")):
            # The whole receipt's category is a shortcut for every item the user has not categorised one by one.
            db.execute("UPDATE receipt_items SET category=?,category_source='receipt' WHERE receipt_id=? AND coalesce(category_source,'')<>'user'",
                       (receipt_category(changes["category"]), record_id))
            if receipt_category(changes["category"]) != row["category"]:  # FR-14 (c): a different category; the same one changes nothing (Q1).
                self.apply_one_category(db, record_id)
        if record_type == "receipt":
            self.bill_counts_on_due_date(db, record_id)
            self.refresh_splits(db, record_id)
            # A sale-or-return change (and its Undo) signs the lines and the subtotal, so the stored item-sum warning has to be worked out again.
            if any(fields[field][1] == "sale_type" for field in changes if field in fields):
                self.refresh_item_sum(db, record_id)
        self.add_evidence(db, record_type, record_id, {"document_id": row["document_id"], "blob_hash": row["blob_hash"],
                                                       "source_key": f"user:correction:{ids[-1]}"}, {"entered_by_user": sorted(changes)})
        return ids

    def bill_summary(self, db, row, items, checks, issues):
        """A kinded bill's rows under its lines (docs/money.md "Bills and their lines"; specs/bill-kinds FR-50): the printed previous balance and payments, then
        what's left between those rows and the amount due, then the amount due. The left-over is the Earlier balance
        when nothing carried is printed and the lines add up to the printed new charges; otherwise it is Not accounted
        for, with the failing check's reason. None for invoices and bills read before kinds (plan P7)."""
        if row["document_kind"] != "bill" or not row["bill_kind"] or row["invoice_json"]:
            return None
        from .document_traces import provenance, reading
        currency, details = row["currency"], self.current_details(row)
        shown = lambda minor: money(minor, currency)  # noqa: E731
        carried = []
        for name, label, sign in (("previous_balance", "Previous balance", 1), ("payments_received", "Payment received", -1)):
            detail = details.get(name) or {}
            if detail.get("minor") is not None:
                carried.append({"label": label, **shown(sign * abs(detail["minor"]) if sign < 0 else detail["minor"]), "field": f"detail:{name}",
                                "line_ids": (detail.get("locator") or {}).get("line_ids", [])})
        due = row["amount_due_minor"]
        source = provenance(db, "receipt", row, "amount_due", result=reading(db, row))
        summary = {"carried": carried, "earlier_balance": None, "gap": None,
                   "amount_due": {**(shown(due) if due is not None else {"minor": None, "display": None}), "line_ids": source.get("line_ids", [])},
                   "due_now": None}
        due_now = details.get("due_now") or {}
        if due_now.get("minor") is not None:  # FR-143: the due-now line as printed, one row below the amount due; it is no part of the sum above.
            summary["due_now"] = {**shown(due_now["minor"]), "label": due_now.get("label"), "date": due_now.get("date"),
                                  "line_ids": (due_now.get("locator") or {}).get("line_ids", [])}
        amounts = [item["line_total_minor"] for item in items if item["review_status"] != "rejected"]
        if due is None or any(amount is None for amount in amounts):
            return summary
        remainder = due - sum(amounts) - sum(item["minor"] for item in carried)
        if not remainder:
            return summary
        lines = next((check for check in checks if check["name"] == "lines"), None)
        new = (details.get("new_charges") or {}).get("minor")
        if not carried and new is not None and lines and lines["passes"]:
            summary["earlier_balance"] = shown(remainder)
            return summary
        failed = [check["name"] for check in checks if not check["passes"]]
        prefixes = (("Amount due: previous balance",) if "carried" in failed else ()) + ("Amount due: the lines", "New charges: the lines", "Amount due:")
        reason = next((issue for prefix in prefixes for issue in issues if issue.startswith(prefix)),
                      f"The rows above add up to {format_minor(due - remainder, currency)}, but the amount due is {format_minor(due, currency)}.")
        summary["gap"] = {**shown(remainder), "reason": reason}
        return summary

    @staticmethod
    def bill_counts_on_due_date(db, receipt_id):
        """A bill counts on its due date (its issue date when none is printed): purchase_date follows them."""
        db.execute("UPDATE receipts SET purchase_date=coalesce(due_date,issue_date,purchase_date) WHERE id=? AND document_kind='bill'", (receipt_id,))

    def _field_text(self, db, row, kind, column):
        """A correctable field as a correction enters it: the merchant's name, a money decimal, sale or return, or the value."""
        if kind == "name":
            return self._merchant_name(db, row[column])
        if kind in ("money", "receipt_money"):
            value = row[column]
            if column == "total_minor" and "printed_total_minor" in row.keys() and row["printed_total_minor"] is not None:
                value = row["printed_total_minor"]  # The printed total, not what was paid after gift cards.
            return money(abs(value) if kind == "receipt_money" else value, row["currency"])["decimal"] if value is not None else None
        if kind == "sale_type":
            return self.effective_receipt_direction(db, row)
        return row[column]

    def correctable(self, db, record_type, row):
        """The fields a person may correct on one record, each with the text a correction takes (docs/money.md
        "Corrections"): [{field, label, kind, value, shown_as, options?}]. shown_as is the record row the field corrects."""
        if record_type == "transaction":
            fields = [(field, TRANSACTION_LABELS[field], kind, self._transaction_text(db, row, field)) for field, (_, kind) in TRANSACTION_CORRECTABLE.items()]
        else:
            fields = [(field, label, kind, self._field_text(db, row, kind, column)) for field, (column, kind, label) in fields_for(record_type, row).items()]
        options = {"category": RECEIPT_CATEGORIES, "sale_type": ("sale", "return"), "direction": ("out", "in"),
                   "type": TRANSACTION_TYPES, "pay_frequency": ("", "52", "26", "24", "12"), "document_kind": ("receipt", "bill")}
        found = []
        for field, label, kind, value in fields:
            if kind == "pay_frequency" and value is not None:
                value = str(value)
            item = {"field": field, "label": label, "kind": kind, "value": value, "shown_as": "merchant" if field in ("provider", "payer") else field}
            if kind in options:
                item["options"] = list(options[kind])
            found.append(item)
        if record_type == "receipt":
            details = self.current_details(row)
            for field, (kind, label) in self.detail_fields(row).items():
                if field == ACCOUNT_HOLDER:
                    found.append({"field": field, "label": label, "kind": kind, "value": (details.get("account_holder") or {}).get("text"), "shown_as": field})
                    continue
                entry, key = self.detail_entry(details, field)
                shown = (money(abs(entry[key]), row["currency"])["decimal"] if entry.get(key) is not None else None) if key == "minor" else entry.get("text")
                found.append({"field": field, "label": label, "kind": kind, "value": shown, "shown_as": field})
        return found

    @staticmethod
    def detail_label(field):
        """What a detail correction is called once its detail is gone from the reading (its history still shows it)."""
        name = field.removeprefix("detail:")
        if name in DETAIL_CORRECTABLE:
            return DETAIL_CORRECTABLE[name][1]
        return "Payment amount" if name.startswith("tenders.") else name.replace("_", " ").capitalize()

    @staticmethod
    def detail_kind(field):
        """How a detail correction's value is shown: money (an amount) or its printed text."""
        name = field.removeprefix("detail:")
        return "money" if name.endswith(".amount") or DETAIL_CORRECTABLE.get(name, ("",))[0] == "money" else "text"

    def reapply_detail(self, db, receipt_id, field, text, currency):
        """A saved detail correction written again after a reading; False when the reading no longer has that detail."""
        row = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        if self.detail_entry(self.current_details(row), field) is None and not (field == ACCOUNT_HOLDER and field in self.detail_fields(row)):
            return False
        self._set_detail(db, receipt_id, field, text, currency)
        return True

    def history(self, record_type, record_id):
        """A record's changes, newest first (docs/money.md "Corrections"): corrections (a statement's rows' too), review
        decisions and corrections received from the family. A correction is undoable while it is its field's latest."""
        if record_type not in RECORD_TABLES:
            raise ValueError("Unknown financial record type.")
        with self.store.connection() as db:
            row = db.execute(f"SELECT * FROM {RECORD_TABLES[record_type]} WHERE id=?", (record_id,)).fetchone()
            if row is None:
                raise ValueError("Financial record not found.")
            currency = row["currency"]
            targets = [(record_type, record_id, None)]
            if record_type == "receipt":
                targets.append(("receipt_item", record_id, None))
            if record_type == "statement":
                for line in db.execute("SELECT t.id,t.posted_date,coalesce(m.canonical_name,t.description_raw) AS name FROM transactions t "
                                       "LEFT JOIN merchants m ON m.id=t.merchant_id WHERE t.statement_id=? ORDER BY t.posted_date,t.id", (record_id,)):
                    targets.append(("transaction", line["id"], {"type": "transaction", "id": line["id"], "label": f"{line['name']} · {line['posted_date']}"}))
            entries = []
            bill = record_type == "receipt" and row["document_kind"] == "bill"
            income_labels = {}
            if record_type == "income_record":
                for line, key in self.income_line_keys(db, record_id):
                    income_labels.update({f"income_line:{key}:current": f"This period: {line['description']}",
                                          f"income_line:{key}:ytd": f"Year to date: {line['description']}"})
            detail_labels = ({field: label for field, (_, label) in self.detail_fields(row).items()} | {"receipt_kind": "Receipt kind", "bill_kind": "Bill kind", "receipt_details": "Receipt details"}
                             if record_type == "receipt" else {})
            for kind, target, shown_row in targets:
                labels = field_labels(kind, bill=bill and kind == "receipt") | (income_labels if kind == "income_record" else {}) | (
                    detail_labels if kind == "receipt" else {})
                if kind == "receipt_item":
                    labels = {f"{field}:{item['position']}": f"{what} {item['description'] or 'item ' + str(item['position'])}"
                              for item in db.execute("SELECT position,description FROM receipt_items WHERE receipt_id=? AND added_key IS NULL", (target,))
                              for field, what in (("price", "Price of"), ("line_kind", "Type of"), ("line_type", "Type of"), ("member", "Person for"),
                                                  *((name, label) for name, (_, label) in ITEM_FIELDS.items()))}
                kinds = ({field: value_kind for field, (_, value_kind) in TRANSACTION_CORRECTABLE.items()} | {"category": "category"} if kind == "transaction"
                         else {field: value_kind for field, (_, value_kind, _) in CORRECTABLE.get(kind, {}).items()})
                latest = dict(db.execute("SELECT field,max(id) FROM record_corrections WHERE record_type=? AND record_id=? GROUP BY field", (kind, target)).fetchall())
                for item in db.execute("SELECT * FROM record_corrections WHERE record_type=? AND record_id=?", (kind, target)):
                    if kind in ("receipt", "income_record") and item["field"].startswith(ADDED_LINE):
                        entries.append(self._added_line_entry(item, currency, latest))
                        continue
                    value_kind = ("money" if item["field"].startswith(("price:", "unit_price:", "paid:")) else "text") if kind == "receipt_item" else (
                        "money" if kind == "income_record" and item["field"].startswith("income_line:") else
                        self.detail_kind(item["field"]) if item["field"].startswith("detail:") else kinds.get(item["field"], "text"))
                    if item["field"].startswith("tax_line:"):
                        _, ref, name = item["field"].split(":")
                        label, _ = tax_identity(ref)
                        labels[item["field"]] = (f"Removed tax line {label}" if name == "removed" else
                                                 f"Tax line {label} {TAX_FIELDS[name][1].lower()}")
                        if name in ("amount", "taxable"):
                            value_kind = "money"
                    shown = (lambda text: format_minor(to_minor(text, currency), currency) if text is not None else None) if value_kind in ("money", "amount", "receipt_money") else (lambda text: text)
                    if item["field"] == "tax_coverage":
                        labels["tax_coverage"] = "Which marks each tax line covers"
                        shown = lambda text, target=target, correction_id=item["id"]: shown_coverage(text, db, target, correction_id)
                    if item["field"].startswith(ADDED_TAX):
                        label = json.loads(item["value"] or item["previous"])["code"]
                        action = "Removed tax line" if not item["value"] else "Added tax line:" if not item["previous"] else "Tax line you added:"
                        labels[item["field"]] = f"{action} {label}"
                        shown = lambda text: shown_added_tax(text, currency)
                    entries.append({"kind": "correction", "id": item["id"], "at": item["created_at"], "who": item["actor"] or "Home Manager",
                                    "field": item["field"], "label": labels.get(item["field"], "Item price" if kind == "receipt_item" else
                                                                       self.detail_label(item["field"]) if item["field"].startswith("detail:") else
                                                                       item["field"].replace("_", " ").capitalize()),
                                    "value_kind": value_kind, "from": shown(item["previous"]), "to": shown(item["value"]), "reason": item["reason"],
                                    "resolved_issues": json.loads(item["resolved_issues_json"]),
                                    "undoable": latest.get(item["field"]) == item["id"] and (kind != "transaction" or item["field"] in TRANSACTION_CORRECTABLE),
                                    "row": shown_row, "_order": (item["created_at"], 1, item["id"])})
            for event in db.execute("SELECT * FROM review_events WHERE record_type=? AND record_id=?", (record_type, record_id)):
                automatic = event["note"] == AUTO_VERIFIED_NOTE and not event["actor"]
                entries.append({"kind": "review", "id": event["id"], "at": event["created_at"],
                                "who": event["actor"] or ("Automatic check" if automatic else "Home Manager"), "automatic": automatic,
                                "from_status": event["previous_status"], "to_status": event["new_status"], "note": event["note"],
                                "_order": (event["created_at"], 0, event["id"])})
            for number, item in enumerate(db.execute("SELECT * FROM family_corrections WHERE direction='received' AND record_type=? AND record_id=? ORDER BY created_at",
                                                     (record_type, record_id))):
                entries.append({"kind": "family", "at": item["created_at"], "who": item["actor"] or "The family", "field": item["field"],
                                "label": field_labels(record_type, bill=bill).get(item["field"], item["field"].replace("_", " ").capitalize()),
                                "from": item["previous"], "to": item["value"], "status": item["status"], "_order": (item["created_at"], 2, number)})
        entries.sort(key=lambda entry: entry.pop("_order"), reverse=True)
        return entries

    def undo_corrections(self, record_type, record_id, ids):
        """Put back what corrections replaced (each the latest of its field), with the issues they resolved. A record the
        correction verified automatically, and nobody has decided since, goes back to needing review."""
        if record_type not in RECORD_TABLES:
            raise ValueError("Unknown financial record type.")
        if not ids:
            raise ValueError("Choose the changes to undo.")
        with self.store.transaction(), self.store.connection() as db:  # The write lock first: "changed again since" is checked on the rows the Undo then writes.
            if db.execute(f"SELECT 1 FROM {RECORD_TABLES[record_type]} WHERE id=?", (record_id,)).fetchone() is None:
                raise ValueError("Financial record not found.")
            rows = [db.execute("SELECT * FROM record_corrections WHERE id=?", (correction_id,)).fetchone() for correction_id in ids]
            for row in rows:
                owned = row is not None and ((row["record_type"], row["record_id"]) == (record_type, record_id) or (
                    record_type == "receipt" and row["record_type"] == "receipt_item" and row["record_id"] == record_id) or (
                    record_type == "statement" and row["record_type"] == "transaction"
                    and db.execute("SELECT 1 FROM transactions WHERE id=? AND statement_id=?", (row["record_id"], record_id)).fetchone()))
                if not owned:
                    raise ValueError("That change isn't part of this record.")
                later = db.execute("SELECT 1 FROM record_corrections WHERE record_type=? AND record_id=? AND field=? AND id>?",
                                   (row["record_type"], row["record_id"], row["field"], row["id"])).fetchone()
                if later:
                    raise ValueError("It was changed again since; correct it instead.")
                if row["record_type"] == "transaction" and row["field"] not in TRANSACTION_CORRECTABLE:
                    raise ValueError("Change a transaction's category on the transaction instead.")
                if row["field"].startswith(ADDED_LINE) and row["value"] is None:  # Putting a removed line back is an add again: the same rules (P3 step 1).
                    self.lines_open(db, row["record_type"], row["record_id"])
            for row in sorted(rows, key=lambda item: -item["id"]):
                if row["field"].startswith(ADDED_LINE):
                    self._undo_added_line(db, row)
                    continue
                if row["record_type"] == "receipt" and row["field"].startswith(ADDED_TAX):
                    self.tax_receipt(db, record_id)
                    self.change_added_tax(db, record_id, row["field"], row["previous"], row["value"], UNDO_REASON)
                    continue
                if row["record_type"] == "receipt" and row["field"].startswith("tax_line:"):
                    self.undo_tax_field(db, record_id, row)
                    continue
                if row["record_type"] == "receipt" and row["field"] == "tax_coverage":
                    self.undo_coverage(db, record_id, row)
                    continue
                if row["record_type"] == "income_record" and row["field"].startswith("income_line:"):
                    self._correct_income_line(db, record_id, row["field"], row["previous"], UNDO_REASON)
                    issues = json.loads(db.execute("SELECT validation_json FROM income_records WHERE id=?", (record_id,)).fetchone()[0])
                    issues += [issue for issue in json.loads(row["resolved_issues_json"]) if issue not in issues]
                    db.execute("UPDATE income_records SET validation_json=? WHERE id=?", (json.dumps(issues), record_id))
                    continue
                if row["record_type"] == "receipt_item":
                    name, position = row["field"].split(":")
                    if self.undo_held_line(db, record_id, row):
                        continue
                    if name in LINE_FIELDS:
                        undo_id = db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,reason,actor,created_at) "
                                             "VALUES('receipt_item',?,?,?,?,?,?,?)", (record_id, row["field"], row["previous"], row["value"], UNDO_REASON,
                                                                                     actor.current(), now())).lastrowid
                        self.remember_line_amount(db, record_id, int(position), name, undo_id)
                        self._set_line(db, record_id, int(position), name, row["previous"])
                    elif name in ITEM_FIELDS:
                        self._correct_item_field(db, record_id, int(position), name, row["previous"], UNDO_REASON, stored=True)
                    else:
                        self._correct_item(db, record_id, int(position), row["previous"], UNDO_REASON, signed=True)
                    continue
                if row["record_type"] == "transaction":
                    self._apply_transaction_correction(db, row["record_id"], {row["field"]: row["previous"]}, UNDO_REASON)
                    continue
                if row["record_type"] == "receipt" and row["field"] in ("receipt_kind", "bill_kind", "receipt_details"):
                    self._undo_kind(db, record_id, row)
                    continue
                self._apply_correction(db, row["record_type"], row["record_id"], {row["field"]: row["previous"]}, UNDO_REASON)
                table = RECORD_TABLES[row["record_type"]]
                issues = json.loads(db.execute(f"SELECT validation_json FROM {table} WHERE id=?", (row["record_id"],)).fetchone()[0])
                issues += [issue for issue in json.loads(row["resolved_issues_json"]) if issue not in issues]
                db.execute(f"UPDATE {table} SET validation_json=? WHERE id=?", (json.dumps(issues), row["record_id"]))
            table = RECORD_TABLES[record_type]
            record = db.execute(f"SELECT review_status,review_source FROM {table} WHERE id=?", (record_id,)).fetchone()
            event = db.execute("SELECT note,actor,created_at FROM review_events WHERE record_type=? AND record_id=? ORDER BY id DESC LIMIT 1",
                               (record_type, record_id)).fetchone()
            first = min(row["created_at"] for row in rows)
            if (record["review_status"], record["review_source"]) == ("verified", "automatic") and event and event["note"] == AUTO_VERIFIED_NOTE \
                    and not event["actor"] and event["created_at"] >= first:
                db.execute(f"UPDATE {table} SET review_status='needs_review',updated_at=? WHERE id=?", (now(), record_id))
                db.execute("INSERT INTO review_events(record_type,record_id,previous_status,new_status,note,created_at,actor) VALUES(?,?,'verified','needs_review',?,?,?)",
                           (record_type, record_id, "Undid a correction", now(), actor.current()))
            if record_type == "receipt" and any(row["field"] in PAID_FIELDS or row["field"].startswith("detail:") for row in rows):
                self.refresh_paid(db, record_id)  # Last, after the restored notes and the revert above.
        return self.record(record_type, record_id)

    # A bill's line corrections after a reading again (docs/money.md "Reading a statement or receipt again"; FR-119) -----------------

    @staticmethod
    def line_state(db, receipt_id):
        """The remembered line amounts by correction id (minor units), the held correction ids, the undone undo rows (as text ids), `read`: the
        amount each position printed in the latest reading, taken from its own items as the guard received them, before any correction, retention
        or sign was applied (the current reading's own amounts, which a correction made now remembers; the `amounts` stay the history of each
        correction). A receipt keeps it on every reading, an empty reading as `{}` and a line printed with no amount as a present key with a null
        value (a position not in it was not printed: kept or added); a bill keeps it only with line corrections. None when never stored (a record
        from before this was kept). `printed`: the ids of the corrections whose remembered amount is the printed one, in the guard's convention,
        before a sale-or-return change signs a whole return's lines; `unprinted`: the ids of a receipt's corrections made on a position its
        reading did not print (a line kept for your work); `basis`: what each kept line last printed, by item id (carry_basis);
        `unprinted_basis`: the basis of the line an `unprinted` correction was made on, by correction id (FR-170). A receipt's correction in
        neither `printed` nor `unprinted` was made before the printed amount was kept."""
        row = db.execute("SELECT details_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        found = (json.loads(row[0]) if row and row[0] else {}).get(LINE_CORRECTIONS) or {}
        return {"amounts": dict(found.get("amounts") or {}), "held": list(found.get("held") or []), "undone": list(found.get("undone") or []),
                "read": dict(found["read"]) if found.get("read") is not None else None, "printed": list(found.get("printed") or []),
                "unprinted": list(found.get("unprinted") or []), "basis": dict(found.get("basis") or {}),
                "unprinted_basis": dict(found.get("unprinted_basis") or {})}

    @staticmethod
    def direction_corrected(db, receipt_id):
        """Whether the receipt has ever had a Sale or return change: its lines may be signed other than as printed (set_receipt_direction)."""
        return db.execute("SELECT 1 FROM record_corrections WHERE record_type='receipt' AND record_id=? AND field='direction'", (receipt_id,)).fetchone() is not None

    @staticmethod
    def save_line_state(db, receipt_id, state):
        row = db.execute("SELECT details_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        details = json.loads(row[0]) if row and row[0] else {}
        if any(value for key, value in state.items() if key != "read") or state["read"] is not None:  # A receipt's empty reading is kept: it is a reading.
            details[LINE_CORRECTIONS] = {key: value for key, value in state.items()
                                       if not (value is None or key in ("unprinted", "basis", "unprinted_basis") and not value)}
        else:
            details.pop(LINE_CORRECTIONS, None)
        db.execute("UPDATE receipts SET details_json=? WHERE id=?", (json.dumps(details) if details or row and row[0] else None, receipt_id))

    @staticmethod
    def held_prefix(position, name, value):
        """How a held correction's reason starts: line N and what was changed (the history's word and the value)."""
        shown = value if value is not None else ("nobody" if name == "member" else "none")
        return f"Your change to line {position} ({HELD_WORDS[name]}: {shown}) wasn't applied:"

    @staticmethod
    def forget_held_reasons(db, receipt_id, prefixes):
        if not prefixes:
            return
        issues = json.loads(db.execute("SELECT validation_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()[0])
        kept = [issue for issue in issues if not issue.startswith(tuple(prefixes))]
        if kept != issues:
            db.execute("UPDATE receipts SET validation_json=? WHERE id=?", (json.dumps(kept), receipt_id))

    @staticmethod
    def price_chain_start(db, receipt_id, position, currency):
        """The amount a line had before the latest unbroken run of price corrections on it: (found, minor) from the `previous` of the run's
        first row. A run breaks where a row's previous is not the value of the row before it (G4). found is False without a price correction."""
        rows = db.execute("SELECT value,previous FROM record_corrections WHERE record_type='receipt_item' AND record_id=? AND field=? ORDER BY id DESC",
                          (receipt_id, f"price:{position}")).fetchall()
        if not rows:
            return False, None
        minor = lambda text: to_minor(text, currency) if text is not None else None  # noqa: E731
        start = rows[0]
        for older in rows[1:]:
            if minor(start["previous"]) != minor(older["value"]):
                break
            start = older
        return True, minor(start["previous"])

    def remember_line_amount(self, db, receipt_id, position, field, correction_id):
        """A line's correction was just written (a bill's or a receipt's, FR-119, FR-170): remember the amount the line has as read, before
        any price correction of yours, so a reading again applies it only to a line that prints that amount. Making the same change again
        replaces a held one: its held mark and reason go. Called before the correction changes the line."""
        row = db.execute("SELECT i.id,i.line_total_minor,r.currency,r.document_kind FROM receipt_items i JOIN receipts r ON r.id=i.receipt_id "
                         "WHERE i.receipt_id=? AND i.position=? AND i.added_key IS NULL", (receipt_id, position)).fetchone()
        if row is None:
            return
        state = self.line_state(db, receipt_id)
        bill = row["document_kind"] == "bill"
        # A receipt's amount is remembered as the latest reading printed it (`read`), never from a stored line, which may hold your own price
        # correction or a Sale or return sign (FR-170): a position in `read` is printed, with its amount or none; a position not in it was not
        # printed (a line kept for your work) and is remembered as `unprinted`, which the guard always holds; a receipt with no `read` at all (stored
        # before it was kept) is remembered from the stored line but not marked as printed: it stays legacy.
        amount, known, unprinted = row["line_total_minor"], False, False
        prior = db.execute("SELECT id FROM record_corrections WHERE record_type='receipt_item' AND record_id=? AND field=? AND id<? ORDER BY id DESC LIMIT 1",
                           (receipt_id, f"price:{position}", correction_id)).fetchone()
        applied = prior is not None and str(prior[0]) not in (*state["held"], *state["undone"])  # An applied price correction: its line is not as read.
        if not bill and state["read"] is not None:
            if str(position) in state["read"]:  # This reading's own amount, or none: the line as read, whatever a price or a sign says.
                amount, known = state["read"][str(position)], True
            else:
                unprinted = True
        elif bill and applied and str(position) in (state["read"] or {}):
            amount = state["read"][str(position)]
        elif applied:
            if str(prior[0]) in state["amounts"]:
                amount, known = state["amounts"][str(prior[0])], str(prior[0]) in state["printed"]
            else:  # Made before amounts were remembered.
                found, before = self.price_chain_start(db, receipt_id, position, row["currency"])
                amount = before if found else amount
        state["amounts"][str(correction_id)] = amount
        if known and not bill:
            state["printed"].append(str(correction_id))
        if unprinted:
            state["unprinted"].append(str(correction_id))
            if str(row["id"]) in state["basis"]:  # What the kept line last printed: a later reading printing that, as the same item, fits (guard_line_corrections).
                state["unprinted_basis"][str(correction_id)] = state["basis"][str(row["id"])]
        replaced = []
        for held in list(state["held"]):
            earlier = db.execute("SELECT field,value FROM record_corrections WHERE id=?", (int(held),)).fetchone()
            if earlier is None or earlier["field"] == f"{field}:{position}":
                state["held"].remove(held)
                if earlier is not None:
                    replaced.append(self.held_prefix(position, field, earlier["value"]))
        self.save_line_state(db, receipt_id, state)
        self.forget_held_reasons(db, receipt_id, replaced)

    @staticmethod
    def printed_item(db, receipt_id, printed, position):
        """Which item the incoming reading printed at `position`, as retention knows an item (item_keys): its normalized description and its
        ordinal among the earlier positions printing the same description and amount. The lines this reading wrote are at their printed positions."""
        names = {row[0]: normalize_name(row[1]) for row in db.execute("SELECT position,description FROM receipt_items WHERE receipt_id=? AND added_key IS NULL",
                                                                      (receipt_id,)) if row[0] in printed}
        return names.get(position), sum(1 for earlier, name in names.items() if earlier < position and name == names.get(position) and printed[earlier] == printed[position])

    def guard_line_corrections(self, db, receipt_id, found, rent, stored, printed=None):
        """A bill or receipt read again (FR-119, FR-170): the ids of the latest line corrections not to apply. A correction goes to the line now at its position
        only when that line prints the amount the correction was made on, or, for a price, exactly the corrected price. Any other is held:
        kept, with the bill back in To check and a reason saying what the line prints now. A held one that fits again is applied and its
        reason goes. One undone while it was held stays off. stored: the lines (position to amount) before this reading, for corrections
        made before amounts were remembered. printed: what the incoming reading's own items print (position to amount), from the caller
        that stored it; a position it holds only through a kept or added line is not in it, so a correction there is held like a missing
        line. A bill keeps reading its stored lines (below)."""
        state = self.line_state(db, receipt_id)
        receipt = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        currency, noun = receipt["currency"], "bill" if receipt["document_kind"] == "bill" else "receipt"
        reading = printed  # The incoming reading's own amounts; None when the caller passed none.
        if noun == "bill" or printed is None:  # A bill's rules are as they were: its lines as stored (FR-119). Without a caller's amounts, so are a receipt's.
            printed = {row[0]: row[1] for row in db.execute("SELECT position,line_total_minor FROM receipt_items WHERE receipt_id=? AND added_key IS NULL", (receipt_id,))}
        # Both sides are as printed: `printed` is this reading's own lines, before any correction, retention or sign is applied, and a correction's
        # remembered amount is the printed amount of the reading it was made on (remember_line_amount). So an amount is always compared signed, and
        # a bought item's correction never fits a returned item of the same size, whatever the lines of the readings before or after it were (FR-170).
        # A receipt's correction made before the printed amount was kept (not in `printed`) cannot tell which sign its stored amount had when the
        # receipt is or was a return, so it is held, never guessed. One made on a position its reading did not print (`unprinted`, a line kept for your work)
        # applies only on exactly its corrected price, or when the same item (description and ordinal) prints again, at its position, the amount that line
        # last printed (`unprinted_basis`); with no such basis (one no reading is known to have printed) it is held.
        signed = noun == "receipt" and (self.direction_corrected(db, receipt_id) or self.effective_receipt_direction(db, receipt) == "return")
        if noun == "bill":  # A bill keeps this reading's amounts only with line corrections (FR-119).
            if found:
                state["read"] = {str(position): minor for position, minor in printed.items() if minor is not None} or None
        elif reading is not None:  # Every receipt, every reading: what each position printed, none for a line with no amount, `{}` for no items (FR-170).
            state["read"] = {str(position): minor for position, minor in reading.items()}
        plain = lambda minor: money(minor, currency)["decimal"] if minor is not None else "no amount"  # noqa: E731
        skipped, held, reasons = set(), [], []
        for item in sorted(found, key=lambda row: int(row["field"].split(":")[1])):
            name, position = item["field"].split(":")
            position = int(position)
            if name == "line_type" and not rent:  # Never applied on this bill.
                continue
            if str(item["id"]) in state["undone"]:
                skipped.add(item["id"])
                continue
            if str(item["id"]) not in state["amounts"]:  # Made before this change: the line's amount at the last reading, as G4 says.
                found_chain, before = self.price_chain_start(db, receipt_id, position, currency)
                state["amounts"][str(item["id"])] = before if found_chain else stored.get(position)
            remembered = state["amounts"][str(item["id"])]
            now_prints = printed.get(position)
            unprinted = str(item["id"]) in state["unprinted"]
            unknown = signed and not unprinted and str(item["id"]) not in state["printed"]
            exact = name == "price" and position in printed and now_prints == (to_minor(item["value"], currency) if item["value"] is not None else None)
            if unprinted:  # Made on a kept line: exactly the corrected price, or what that line last printed, printed again by the same item.
                basis = state["unprinted_basis"].get(str(item["id"]))
                fits = exact or (basis is not None and reading is not None and position in printed and now_prints == basis[1]
                                 and self.printed_item(db, receipt_id, printed, position) == (basis[0], basis[2]))
            else:
                fits = not unknown and position in printed and (now_prints == remembered or exact)
            if fits:
                continue
            skipped.add(item["id"])
            held.append(str(item["id"]))
            what = self.held_prefix(position, name, item["value"])
            if position not in printed:
                prints = (f"the {noun} no longer has a line {position}." if unprinted else
                          f"the {noun} no longer has a line {position}; it printed {plain(remembered)}.")
            elif unprinted:
                prints = (f"it was made on a line this {noun} had not printed (one you worked on), and line {position} now prints {plain(now_prints)}, "
                          f"so it can't tell that is the line it was made on.")
            elif unknown:
                prints = (f"it was made before the amount a line printed was kept, and this receipt's amounts change sign with Sale or return, "
                          f"so it can't tell that line {position}, which prints {plain(now_prints)}, is the line it was made on.")
            else:
                prints = f"that line now prints {plain(now_prints)}, not {plain(remembered)}."
            reasons.append(f"{what} {prints} Check the {noun}'s {'lines' if noun == 'bill' else 'items'} and make the change again on the right line.")
        state["held"] = held
        self.save_line_state(db, receipt_id, state)
        if reasons:
            issues = json.loads(db.execute("SELECT validation_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()[0])
            db.execute("UPDATE receipts SET review_status='needs_review',review_source=NULL,validation_json=? WHERE id=?",
                       (json.dumps([*issues, *(reason for reason in reasons if reason not in issues)]), receipt_id))
        return skipped

    def undo_held_line(self, db, receipt_id, row):
        """Undo a correction that is held (nothing was applied, so nothing is put back): its undo row is written as for any, the line now at
        its position keeps its own values, the held mark and reason go, and later readings skip the field until it is corrected again.
        False when the correction is not held."""
        state = self.line_state(db, receipt_id)
        if str(row["id"]) not in state["held"]:
            return False
        name, position = row["field"].split(":")
        undo_id = db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,reason,actor,created_at) "
                             "VALUES('receipt_item',?,?,?,?,?,?,?)", (receipt_id, row["field"], row["previous"], row["value"], UNDO_REASON,
                                                                     actor.current(), now())).lastrowid
        state["held"].remove(str(row["id"]))
        state["undone"].append(str(undo_id))
        self.save_line_state(db, receipt_id, state)
        self.forget_held_reasons(db, receipt_id, [self.held_prefix(int(position), name, row["value"])])
        return True

    def apply_corrections(self, db, record_type, record_id, stored=None, printed=None):
        """Re-apply the latest correction of each field after an extraction rewrote the model's values. stored: a bill's lines
        (position to amount) as they were before this reading; with it, a bill's or receipt's line correction goes only to a line that prints the
        amount it was made on and is held otherwise (FR-119, FR-170). printed: the incoming reading's own amounts by position (see
        guard_line_corrections). A caller that passes none gets every correction re-applied by position.
        Return whether a tax mark was applied, for flag refresh after replacing the tax lines."""
        mark_applied = False
        if record_type == "receipt":
            rent = db.execute("SELECT bill_kind FROM receipts WHERE id=?", (record_id,)).fetchone()[0] == "rent"
            found = db.execute("SELECT id,field,value FROM record_corrections c WHERE record_type='receipt_item' AND record_id=? "
                               "AND id=(SELECT max(id) FROM record_corrections WHERE record_type=c.record_type AND record_id=c.record_id AND field=c.field)",
                               (record_id,)).fetchall()
            skipped = self.guard_line_corrections(db, record_id, found, rent, stored, printed) if stored is not None else set()
            # A rent type first (only on a bill read as rent), then a line kind, so a person's line kind wins over the
            # rent type's mapping (specs/bill-kinds plan "Replaying line corrections on a re-read").
            for item in sorted(found, key=lambda row: not row["field"].startswith("line_type:")):
                name, position = item["field"].split(":")
                if name == "line_type" and not rent:
                    continue
                if item["id"] in skipped:  # Held, or undone while held: this reading leaves its line as it prints.
                    continue
                if name in LINE_FIELDS:  # A bill line's type or person, as the person set it.
                    self._set_line(db, record_id, int(position), name, item["value"])
                    continue
                currency = db.execute("SELECT currency FROM receipts WHERE id=?", (record_id,)).fetchone()[0]
                if name in ITEM_FIELDS:  # An item's name, code, count or price each, as the person set it.
                    mark_applied |= name == "tax_code"
                    value, _ = self.item_value(name, item["value"], currency, stored=True)
                    db.execute(f"UPDATE receipt_items SET {ITEM_FIELDS[name][0]}=? WHERE receipt_id=? AND position=? AND added_key IS NULL", (value, record_id, int(position)))
                    continue
                price = to_minor(item["value"], currency) if item["value"] is not None else None
                db.execute("UPDATE receipt_items SET line_total_minor=? WHERE receipt_id=? AND position=? AND added_key IS NULL", (price, record_id, int(position)))
        table = RECORD_TABLES[record_type]
        fields = fields_for(record_type, db.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone())
        latest = db.execute("SELECT field,value FROM record_corrections c WHERE record_type=? AND record_id=? "
                            "AND id=(SELECT max(id) FROM record_corrections WHERE record_type=c.record_type AND record_id=c.record_id AND field=c.field)",
                            (record_type, record_id)).fetchall()
        if not latest:
            return mark_applied
        stored_json, currency = db.execute(f"SELECT validation_json,currency FROM {table} WHERE id=?", (record_id,)).fetchone()
        issues = json.loads(stored_json)
        for field, text in sorted(latest, key=lambda pair: (pair[0] != "document_kind", pair[0] == "direction")):
            if field.startswith("detail:"):
                if record_type == "receipt" and self.reapply_detail(db, record_id, field, text, currency):
                    issues = [issue for issue in issues if not issue.startswith(self.detail_label(field))]
                continue
            if field == "document_kind":
                value, _ = self._correction_value(db, "document_kind", field, text)
                db.execute("UPDATE receipts SET document_kind=? WHERE id=?", (value, record_id))
                fields = fields_for(record_type, db.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone())
            if field not in fields:  # A field this kind of record no longer shows (a receipt read again as a bill).
                continue
            column, kind, label = fields[field]
            value, _ = self._correction_value(db, kind, field, text, stored=True, currency=currency)
            if kind == "receipt_money" and value is not None:
                current = db.execute("SELECT * FROM receipts WHERE id=?", (record_id,)).fetchone()
                value *= -1 if self.effective_receipt_direction(db, current) == "return" else 1
            if kind == "sale_type":
                self.set_receipt_direction(db, record_id, value)
            else:
                db.execute(f"UPDATE {table} SET {column}=? WHERE id=?", (value, record_id))
            issues = [issue for issue in issues if not issue.startswith(label)]
        db.execute(f"UPDATE {table} SET validation_json=? WHERE id=?", (json.dumps(issues), record_id))
        if record_type == "receipt":
            self.bill_counts_on_due_date(db, record_id)
        return mark_applied

    @staticmethod
    def income_line_keys(db, income_id):
        """Match a pay line by its group, description and occurrence across readings of the same stub. A line you added is not matched this
        way: it has its own key (docs/money.md "Corrections"), so it never takes a read line's place in the count."""
        seen = Counter()
        found = []
        for line in db.execute("SELECT * FROM income_lines WHERE income_record_id=? AND added_key IS NULL ORDER BY position", (income_id,)):
            name = (line["line_group"], normalize_name(line["description"]))
            ordinal = seen[name]
            seen[name] += 1
            key = hashlib.sha256(f"{name[0]}\0{name[1]}\0{ordinal}".encode()).hexdigest()[:24]
            found.append((line, key))
        return found

    def _correct_income_line(self, db, income_id, field, text, reason):
        _, key, name = field.split(":")
        if name not in ("current", "ytd"):
            raise ValueError("Choose this period or year to date.")
        matched = next((line for line, candidate in self.income_line_keys(db, income_id) if candidate == key), None)
        if matched is None:
            raise ValueError("This pay line is no longer in the reading.")
        currency = db.execute("SELECT currency FROM income_records WHERE id=?", (income_id,)).fetchone()[0]
        column = "current_minor" if name == "current" else "ytd_minor"
        value, stored = self._correction_value(db, "money", name, text, currency=currency)
        previous = money(matched[column], currency)["decimal"] if matched[column] is not None else None
        db.execute(f"UPDATE income_lines SET {column}=?,updated_at=? WHERE id=?", (value, now(), matched["id"]))
        # Notes about this line's amount clear as for other fields; undo puts them back (FR-23).
        issues = json.loads(db.execute("SELECT validation_json FROM income_records WHERE id=?", (income_id,)).fetchone()[0])
        label = self.income_line_label(matched, name)
        resolved = [issue for issue in issues if issue.startswith(label)]
        db.execute("UPDATE income_records SET validation_json=?,updated_at=? WHERE id=?",
                   (json.dumps([issue for issue in issues if not issue.startswith(label)]), now(), income_id))
        return db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,resolved_issues_json,reason,actor,created_at) "
                          "VALUES('income_record',?,?,?,?,?,?,?,?)",
                          (income_id, field, stored, previous, json.dumps(resolved), clean_reason(reason), actor.current(), now())).lastrowid

    @staticmethod
    def income_line_label(line, name):
        """What a pay line's amount is called in its notes and history: "This period: Regular" or "Year to date: Regular"."""
        return f"{'This period' if name == 'current' else 'Year to date'}: {line['description']}"

    def correct_income_line(self, income_id, position, changes, reason=None):
        if not changes or set(changes) - {"current", "ytd"}:
            raise ValueError("Choose this period or year to date.")
        with self.store.transaction(), self.store.connection() as db:  # The write lock first, so a line you added is read and written in one step.
            added = db.execute("SELECT * FROM income_lines WHERE income_record_id=? AND position=? AND added_key IS NOT NULL", (income_id, position)).fetchone()
            if added is not None:  # A line you added: one new version of its own chain, whatever the amounts changed.
                ids = [self._correct_added_pay_line(db, added, changes, reason)]
            else:
                line = next(((row, key) for row, key in self.income_line_keys(db, income_id) if row["position"] == position), None)
                if line is None:
                    raise ValueError("Pay line not found.")
                ids = [self._correct_income_line(db, income_id, f"income_line:{line[1]}:{name}", text, reason)
                       for name, text in changes.items()]
        return {**self.record("income_record", income_id), "correction_ids": ids}

    def remove_pay_line(self, income_id, position):
        """Remove a pay line you added (docs/money.md "Corrections"): a new version of its chain with no line. A line the reading read can't be
        removed; correct its amounts instead."""
        with self.store.transaction(), self.store.connection() as db:  # The write lock first, so the line is read and removed in one step.
            stub = db.execute("SELECT * FROM income_records WHERE id=?", (income_id,)).fetchone()
            if stub is None:
                raise ValueError("Financial record not found.")
            line = db.execute("SELECT * FROM income_lines WHERE income_record_id=? AND position=?", (income_id, position)).fetchone()
            if line is None:
                raise ValueError("Pay line not found.")
            if line["added_key"] is None:
                raise ValueError("Only a line you added can be removed; correct a read line's amounts instead.")
            if stub["review_status"] == "rejected":
                raise ValueError("A rejected record's lines can't be removed.")
            self._remove_added_pay_line(db, stub, line, None)
        return self.record("income_record", income_id)

    def apply_income_line_corrections(self, db, income_id):
        """Re-apply each pay line's latest correction after a reading; a corrected line's notes stay cleared."""
        keys = {key: line for line, key in self.income_line_keys(db, income_id)}
        currency, stored_json = db.execute("SELECT currency,validation_json FROM income_records WHERE id=?", (income_id,)).fetchone()
        issues = json.loads(stored_json)
        latest = db.execute("SELECT field,value FROM record_corrections c WHERE record_type='income_record' AND record_id=? "
                            "AND field LIKE 'income_line:%' AND id=(SELECT max(id) FROM record_corrections "
                            "WHERE record_type=c.record_type AND record_id=c.record_id AND field=c.field)", (income_id,)).fetchall()
        for field, text in latest:
            _, key, name = field.split(":")
            if key in keys and name in ("current", "ytd"):
                column = "current_minor" if name == "current" else "ytd_minor"
                value = to_minor(text, currency) if text is not None else None
                db.execute(f"UPDATE income_lines SET {column}=?,updated_at=? WHERE id=?", (value, now(), keys[key]["id"]))
                label = self.income_line_label(keys[key], name)
                issues = [issue for issue in issues if not issue.startswith(label)]
        if latest:
            db.execute("UPDATE income_records SET validation_json=? WHERE id=?", (json.dumps(issues), income_id))

    def correct_item(self, receipt_id, position, price, reason=None):
        """Keep an item price correction by printed position across re-readings (docs/money.md)."""
        return self.correct_item_fields(receipt_id, position, {"price": price}, reason)

    def correct_item_fields(self, receipt_id, position, changes, reason=None):
        """Correct a receipt item's row: its name, code, quantity, unit price, line total (price) and Paid, each kept by printed
        position across re-readings and undone on its own (docs/money.md "Corrections"). One write for all of them. A Paid that
        leaves the receipt unable to add up is refused and nothing is saved (paid_problem)."""
        if not changes or set(changes) - {"price", *ITEM_FIELDS}:
            raise ValueError("Choose the item's name, code, quantity, unit price, line total, tax code or paid.")
        with self.store.transaction(), self.store.connection() as db:  # The write lock first, so a line you added is read and written in one step.
            receipt = (self.lines_open(db, "receipt", receipt_id) if "tax_code" in changes else
                       db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone())
            if "tax_code" in changes and receipt["document_kind"] == "bill":
                raise ValueError("A bill's line has no tax code.")
            if "paid" in changes:
                self.check_paid_offered(receipt)
                stored = db.execute("SELECT paid_minor FROM receipt_items WHERE receipt_id=? AND position=?", (receipt_id, position)).fetchone()
                if stored is not None and stored[0] is None and not str(changes["paid"] or "").strip():
                    changes = {field: text for field, text in changes.items() if field != "paid"}  # Worked out already: nothing to clear.
                    if not changes:
                        return {"record": self.record("receipt", receipt_id), "correction_ids": []}
            added = db.execute("SELECT * FROM receipt_items WHERE receipt_id=? AND position=? AND added_key IS NOT NULL", (receipt_id, position)).fetchone()
            if added is not None:  # A line you added: one new version of its own chain for the whole save.
                ids = [self._correct_added_item(db, receipt, added, changes, reason)]
            else:
                ids = [self._correct_item(db, receipt_id, position, text, reason) if field == "price"
                       else self._correct_item_field(db, receipt_id, position, field, text, reason) for field, text in changes.items()]
            if "paid" in changes:
                self.refuse_paid_problem(db, receipt_id)
        return {"record": self.record("receipt", receipt_id), "correction_ids": ids}

    @staticmethod
    def check_paid_offered(receipt):
        """An item's Paid is set on a receipt that has a total to share out; a bill's line takes its amount only (docs/money.md "Corrections")."""
        if receipt is None:
            raise ValueError("Receipt not found.")
        if receipt["document_kind"] == "bill":
            raise ValueError("A bill's line has no Paid to set; correct its amount.")
        if receipt["total_minor"] is None:
            raise ValueError("Record the receipt's total first: an item's Paid is its share of it.")

    def refuse_paid_problem(self, db, receipt_id):
        """Raise (rolling the save back) when the Paid amounts you set can't be met: what is left of the amount paid has no item without a Paid of
        yours to take it, or turns such an item's share the other way round (docs/money.md "Item categories and splits")."""
        problem = self.paid_problem(db, receipt_id)
        if problem:
            raise ValueError(problem)

    def paid_problem(self, db, receipt_id):
        """Why the receipt's own division can't meet the Paid amounts you set, or None. Read on the receipt's amount paid, before any family share."""
        found = self.split_inputs(db, receipt_id)
        if found is None:
            return None
        receipt, items, targets, _ = found
        _, target, currency = targets[0]
        problems = []
        self.shares(receipt, items, target, currency, None, problems=problems)
        if not problems:
            return None
        total = format_minor(target, currency)
        if problems[-1].unplaced:
            return (f"The Paid amounts you set don't add up to what this receipt paid ({total}), and no item is left without one to take the difference. "
                    "Change one, or clear one so it's worked out.")
        if problems[-1].flipped:
            return (f"The Paid amounts you set come to more than this receipt {'paid' if target >= 0 else 'refunded'} ({total}): {problems[-1].flipped} "
                    f"would be left with {'less than nothing' if target >= 0 else 'a charge'}. Lower one, or clear one so it's worked out.")
        return None

    @staticmethod
    def item_value(field, text, currency, stored=False):
        """An item field as entered: (column value, the text kept with the correction). stored re-applies or puts back a
        value as it was kept or read, without the entry rules (a printed quantity may be "2x")."""
        text = " ".join(str(text).split()) if text is not None else ""
        if field in ITEM_MONEY:
            if not text:
                return None, None
            minor = to_minor(text, currency)
            if minor < 0 and not stored:
                raise ValueError(f"Enter the {'unit price' if field == 'unit_price' else 'amount paid'} as a positive amount.")
            if field == "paid":  # A magnitude: the line's sign signs it (split_inputs).
                minor = abs(minor)
            return minor, money(minor, currency)["decimal"]
        if stored:
            return text or None, text or None
        if field == "description":
            if not text or len(text) > 200:
                raise ValueError("Enter the item's name, up to 200 characters.")
        elif field == "tax_code":
            text = splits.printed_code(text)
            if len(text) > 10:
                raise ValueError("Keep the tax code to 10 characters or fewer.")
        elif field == "product_code" and len(text) > 60:
            raise ValueError("Keep the code to 60 characters or fewer.")
        elif field == "quantity" and text:
            try:
                count = Decimal(text.replace(",", ""))
            except InvalidOperation:
                count = None
            if count is None or not count.is_finite() or count <= 0 or len(text) > 20:
                raise ValueError("Enter the quantity as a number, such as 9 or 1.5.")
        return text or None, text or None

    def _correct_item_field(self, db, receipt_id, position, field, text, reason, stored=False):
        row = db.execute("SELECT i.*,r.currency FROM receipt_items i JOIN receipts r ON r.id=i.receipt_id WHERE i.receipt_id=? AND i.position=? AND i.added_key IS NULL",
                         (receipt_id, position)).fetchone()
        if row is None:
            raise ValueError("Receipt item not found.")
        column = ITEM_FIELDS[field][0]
        value, shown = self.item_value(field, text, row["currency"], stored)
        previous = money(row[column], row["currency"])["decimal"] if field in ITEM_MONEY and row[column] is not None else row[column]
        correction_id = db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,reason,actor,created_at) "
                                   "VALUES('receipt_item',?,?,?,?,?,?,?)", (receipt_id, f"{field}:{position}", shown, previous,
                                                                           clean_reason(reason), actor.current(), now())).lastrowid
        self.remember_line_amount(db, receipt_id, position, field, correction_id)
        db.execute(f"UPDATE receipt_items SET {column}=?,updated_at=? WHERE receipt_id=? AND position=? AND added_key IS NULL", (value, now(), receipt_id, position))
        if field == "tax_code":
            self.refresh_taxed(db, receipt_id)
        if field in ("paid", "tax_code"):
            self.refresh_splits(db, receipt_id)
        return correction_id

    def correct_line(self, receipt_id, position, field, value, reason=None, members=None):
        """A bill line's type (line_kind) or whose it is (member: a family member's id, or None for nobody), kept by printed
        position across re-readings like a price (docs/money.md "Bills and their lines"). members: the ids a person may be
        given, when the family is known here; otherwise any id the line already had or none. A rent bill's line takes a
        rent type (line_type, which also sets its line_kind); its line_kind is refused once it has a rent type
        (specs/bill-kinds FR-45)."""
        if field not in LINE_FIELDS:
            raise ValueError("Choose the line's type or person.")
        value = " ".join(str(value).split()) or None if value is not None else None
        if field == "line_kind" and value not in (None, *LINE_KINDS):
            raise ValueError("Choose one of the listed line types.")
        if field == "line_type" and value not in (None, *RENT_LINE_TYPES):
            raise ValueError("Choose one of the rent bill's line types.")
        with self.store.transaction(), self.store.connection() as db:  # The write lock first, so a line you added is read and written in one step.
            row = db.execute("SELECT i.*,r.bill_kind FROM receipt_items i JOIN receipts r ON r.id=i.receipt_id WHERE i.receipt_id=? AND i.position=? "
                             "AND r.document_kind='bill'", (receipt_id, position)).fetchone()
            if row is None:
                raise ValueError("Bill line not found.")
            if field == "line_type" and row["bill_kind"] != "rent":
                raise ValueError("Only a rent bill's lines have a rent type.")
            if field == "line_kind" and row["bill_kind"] == "rent" and row["line_type"] is not None:
                raise ValueError("Choose one of the rent bill's line types.")
            if field == "member" and value is not None and value not in (members or ()) and value != row["member_id"]:
                raise ValueError("Choose someone in the family.")
            if row["added_key"] is not None:  # A line you added: a version of its own chain (a rent type sets its line kind too, as _set_line does).
                fields = ({"member_id": value} if field == "member" else {"line_type": value, "line_kind": RENT_LINE_KINDS.get(value) if value else row["line_kind"]}
                          if field == "line_type" else {"line_kind": value})
                correction_id = self._set_added_item(db, db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone(), row, fields, reason)
            else:
                correction_id = self._correct_read_line(db, row, receipt_id, position, field, value, reason)
        return {"record": self.record("receipt", receipt_id), "correction_ids": [correction_id]}  # After the commit, so the answer is the stored state.

    def _correct_read_line(self, db, row, receipt_id, position, field, value, reason):
        correction_id = db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,reason,actor,created_at) "
                                   "VALUES('receipt_item',?,?,?,?,?,?,?)", (receipt_id, f"{field}:{position}", value, row[LINE_FIELDS[field]],
                                                                           clean_reason(reason), actor.current(), now())).lastrowid
        self.remember_line_amount(db, receipt_id, position, field, correction_id)
        self._set_line(db, receipt_id, position, field, value)
        return correction_id

    def _set_line(self, db, receipt_id, position, field, value):
        if field == "member":
            db.execute("UPDATE receipt_items SET member_id=?,member_source=CASE WHEN ? IS NULL THEN NULL ELSE 'user' END,updated_at=? "
                       "WHERE receipt_id=? AND position=? AND added_key IS NULL", (value, value, now(), receipt_id, position))
        elif field == "line_type":  # A rent type and the line kind it is stored with; cleared, the line keeps its line kind.
            db.execute("UPDATE receipt_items SET line_type=?,line_kind=coalesce(?,line_kind),updated_at=? WHERE receipt_id=? AND position=? AND added_key IS NULL",
                       (value, RENT_LINE_KINDS.get(value) if value else None, now(), receipt_id, position))
        else:
            db.execute("UPDATE receipt_items SET line_kind=?,updated_at=? WHERE receipt_id=? AND position=? AND added_key IS NULL", (value, now(), receipt_id, position))
        self.refresh_splits(db, receipt_id)

    @staticmethod
    def effective_receipt_direction(db, row):
        """An explicit direction also survives a missing or zero total."""
        saved = db.execute("SELECT value FROM record_corrections WHERE record_type='receipt' AND record_id=? AND field='direction' ORDER BY id DESC LIMIT 1",
                           (row["id"],)).fetchone()
        if saved and saved[0] in ("sale", "return"):
            return saved[0]
        for field in ("total_minor", "subtotal_minor", "tax_minor", "tip_minor", "discount_minor"):
            if row[field]:
                return "return" if row[field] < 0 else "sale"
        return "sale"

    def _correct_item(self, db, receipt_id, position, price, reason, signed=False):
        row = db.execute("SELECT i.*,r.currency,r.total_minor FROM receipt_items i JOIN receipts r ON r.id=i.receipt_id "
                         "WHERE i.receipt_id=? AND i.position=? AND i.added_key IS NULL", (receipt_id, position)).fetchone()
        if row is None:
            raise ValueError("Receipt item not found.")
        value, _ = self._correction_value(db, "money" if signed else "receipt_money", "price", price, currency=row["currency"])
        if value is not None:
            value = abs(value)  # Undo restores the price, keeping any later sale/return direction change.
            receipt = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
            negative = row["line_total_minor"] < 0 if row["line_total_minor"] else self.effective_receipt_direction(db, receipt) == "return"
            value *= -1 if negative else 1
        decimal = lambda amount: money(amount, row["currency"])["decimal"] if amount is not None else None
        correction_id = db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,reason,actor,created_at) "
                                   "VALUES('receipt_item',?,?,?,?,?,?,?)", (receipt_id, f"price:{position}", decimal(value), decimal(row["line_total_minor"]),
                                                                           clean_reason(reason), actor.current(), now())).lastrowid
        self.remember_line_amount(db, receipt_id, position, "price", correction_id)
        db.execute("UPDATE receipt_items SET line_total_minor=?,updated_at=? WHERE receipt_id=? AND position=? AND added_key IS NULL", (value, now(), receipt_id, position))
        self.refresh_splits(db, receipt_id)
        self.refresh_item_sum(db, receipt_id)
        return correction_id

    # Lines you add (docs/money.md "Corrections") --------------------------------------------------------------------
    # A line the model missed is a row after the read lines, with a chain of corrections of its own on the record (field
    # "added_line:<key>"), so a later reading never mistakes it for a read line, whose corrections are kept by printed position.

    # Earlier extractions (docs/money.md "Restoring an earlier extraction") -------------------------------------------------------------

    @staticmethod
    def extraction_choice(run, receipt):
        """One succeeded extraction of a receipt's or bill's own document version, as the History tab lists it: when, which extraction version,
        the total it read, whether it is the one recorded now, and whether it can be recorded again (why not, when not)."""
        bill = receipt["document_kind"] == "bill"
        result = json.loads(run["result_json"] or "null") or {}
        normalized = result.get("normalized")
        why = ("It was read as a " + ("receipt" if bill else "bill") + ", not as this " + ("bill" if bill else "receipt") + "."
               if run["document_type"] != ("bill" if bill else "receipt") else
               "It read this file as several receipts or bills." if result.get("segments") or receipt["segment"] else
               "It recorded nothing." if not isinstance(normalized, dict) or not normalized.get("currency") else None)
        total = None if why else normalized.get("total_minor", normalized.get("amount_due_minor"))
        return {"run_id": run["id"], "created_at": run["created_at"], "extraction_version": run["prompt_version"],
                "total": money(total, normalized["currency"]) if total is not None else None,
                "recorded": run["id"] == receipt["extraction_run_id"], "restorable": why is None, "why": why}

    @staticmethod
    def extraction_runs(db, receipt):
        """A receipt's or bill's document version's succeeded extractions, newest first (Extract again keeps each run and its result)."""
        return db.execute("SELECT x.id,x.parse_run_id,x.created_at,x.prompt_version,x.document_type,x.result_json FROM extraction_runs x "
                          "JOIN parse_runs p ON p.id=x.parse_run_id WHERE p.blob_hash=? AND x.status='succeeded' ORDER BY x.created_at DESC,x.id DESC",
                          (receipt["blob_hash"],)).fetchall()

    def earlier_extractions(self, receipt_id):
        """Every extraction of the record's document version the History tab offers to restore (extraction_choice), newest first."""
        with self.store.connection() as db:
            receipt = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
            if receipt is None:
                raise ValueError("Financial record not found.")
            return [self.extraction_choice(run, receipt) for run in self.extraction_runs(db, receipt)]

    def restore_extraction(self, receipt_id, run_id):
        """Record an earlier extraction of this receipt or bill again, as Extract again records a new one: the same publication, so your
        corrections and the lines you added or worked on are kept on top. It waits for your Confirm, with a review note and a History entry.
        All or nothing; refused with a message on a record you confirmed or rejected, for the run recorded now, and for one it can't record."""
        with self.store.transaction():
            with self.store.connection() as db:
                found = db.execute("SELECT review_status FROM receipts WHERE id=?", (receipt_id,)).fetchone()
                if found is not None and found["review_status"] == "rejected":
                    raise ValueError("This record is rejected, so an earlier extraction can't be restored.")
                receipt = self.lines_open(db, "receipt", receipt_id)  # Also: not in Trash, and the document's latest version.
                if receipt["review_status"] == "verified" and receipt["review_source"] == "user":
                    raise ValueError("This record is confirmed. Send it back to review before restoring an earlier extraction.")
                run = next((row for row in self.extraction_runs(db, receipt) if row["id"] == run_id), None)
                if run is None:
                    raise ValueError("That extraction isn't one of this document version's.")
                choice = self.extraction_choice(run, receipt)
                if choice["recorded"]:
                    raise ValueError("That extraction is the one recorded now.")
                if not choice["restorable"]:
                    raise ValueError(choice["why"])
                normalized = json.loads(run["result_json"])["normalized"]
            note = f"Restored the extraction of {run['created_at'][:10]} ({run['prompt_version']}); check it and Confirm."
            record = {**normalized, "issues": [*(normalized.get("issues") or []), note]}
            source = {"document_id": receipt["document_id"], "blob_hash": receipt["blob_hash"], "parse_run_id": run["parse_run_id"],
                      "source_key": "extraction:" + run["id"], "run_id": run["id"], "segment": 0, "kind_change": False}
            try:
                (self.publish_bill if receipt["document_kind"] == "bill" else self.publish_receipt)(record, source, "needs_review")
            except (KeyError, TypeError, AttributeError) as exc:  # A result saved in a shape this version no longer records.
                raise ValueError("This extraction was saved by an older version of the app and can't be recorded again.") from exc
            with self.store.connection() as db:
                db.execute("INSERT INTO review_events(record_type,record_id,previous_status,new_status,note,created_at,actor) VALUES('receipt',?,?,'needs_review',?,?,?)",
                           (receipt_id, receipt["review_status"], note, now(), actor.current()))
        return self.record("receipt", receipt_id)

    @staticmethod
    def lines_open(db, record_type, record_id):
        """The record a line may be added to (FR-01), or a ValueError saying why not: it exists, isn't rejected, its document isn't in Trash
        and it is the document's latest version. Whether Correct… is open is the page's rule, as for every row edit."""
        row = db.execute(f"SELECT * FROM {RECORD_TABLES[record_type]} WHERE id=?", (record_id,)).fetchone()
        if row is None:
            raise ValueError("Financial record not found.")
        if row["review_status"] == "rejected":
            raise ValueError("A rejected record can't take a new line.")
        document = db.execute("SELECT deleted_at,current_hash FROM occurrences WHERE id=?", (row["document_id"],)).fetchone()
        if document is not None:
            if document["deleted_at"]:
                raise ValueError("Restore this document from Trash to add a line.")
            if row["blob_hash"] != document["current_hash"]:
                raise ValueError("Open the latest version of this document to add a line.")
        return row

    @staticmethod
    def check_added_key(key):
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            raise ValueError("Send the line's key: 32 characters, 0-9 and a-f.")

    @staticmethod
    def added_line_json(item, currency):
        """A receipt or bill line as its chain keeps it: money as exact decimal text, magnitudes (the receipt's direction signs the row). paid,
        the line's Paid you set, is there only when set, so a line without one is kept as it was before Paid could be set."""
        decimal = lambda minor: money(abs(minor), currency)["decimal"] if minor is not None else None
        paid = item["paid_minor"] if "paid_minor" in item.keys() else None
        return json.dumps({"description": item["description"], "price": decimal(item["line_total_minor"]), "quantity": item["quantity"],
                           "unit_price": decimal(item["unit_price_minor"]), "product_code": item["product_code"], "line_holder": item["line_holder"],
                           "line_kind": item["line_kind"], "line_type": item["line_type"], "member_id": item["member_id"],
                           **({"tax_code": item["tax_code"]} if item["tax_code"] else {}),
                           **({"paid": decimal(paid)} if paid is not None else {})}, sort_keys=True)

    @staticmethod
    def added_line_summary(line, currency):
        """One line of text for a chain row's line, for the history: "Bag fee · 0.50 USD" (· "2 × 0.25 USD" · "for Sam")."""
        if line is None:
            return None
        if "group" in line:  # A pay stub's line: "Bonus · Earnings · 100.00 USD this period · 1,200.00 USD year to date".
            title = dict(paystub.GROUPS).get(line["group"], line["group"])
            return " · ".join([line["description"], title, *(f"{format_minor(to_minor(line[name], currency), currency)} {when}"
                                                                  for name, when in (("current", "this period"), ("ytd", "year to date")) if line.get(name) is not None)])
        parts = [line["description"], format_minor(to_minor(line["price"], currency), currency)]
        if line.get("quantity") and line.get("unit_price"):
            parts.append(f"{line['quantity']} \u00d7 {format_minor(to_minor(line['unit_price'], currency), currency)}")
        if line.get("line_holder"):
            parts.append(f"for {line['line_holder']}")
        if line.get("paid") is not None:
            parts.append(f"paid {format_minor(to_minor(line['paid'], currency), currency)}")
        return " \u00b7 ".join(parts)

    @staticmethod
    def _added_line_entry(item, currency, latest):
        """One chain row as a history entry: Added, Removed (a removal, or an add undone) or the line's change."""
        before, after = (json.loads(item[name]) if item[name] else None for name in ("previous", "value"))
        what = "Added line" if before is None else "Removed line" if after is None else "Line you added"
        return {"kind": "correction", "id": item["id"], "at": item["created_at"], "who": item["actor"] or "Home Manager", "field": item["field"],
                "label": f"{what}: {(after or before)['description']}", "value_kind": "line", "added": True,
                "from": Ledger.added_line_summary(before, currency), "to": Ledger.added_line_summary(after, currency), "reason": item["reason"],
                "resolved_issues": [], "undoable": latest.get(item["field"]) == item["id"], "row": None, "_order": (item["created_at"], 1, item["id"])}

    @staticmethod
    def counts_lines_sum(db, receipt, read_only=False):
        """Whether a bill's total is the sum of its lines, not a printed amount, so a change to its lines moves it (docs/money.md "Bills and
        their lines"): a bill (not an invoice) whose latest reading counted its lines' sum because it read no new charges, no correction of its
        total of yours stands, and its total equals its lines' sum now. Asked before the lines change. read_only: the sum of the lines a reading
        wrote or kept, without the lines you added (asked after a reading, before they are counted again)."""
        if receipt["document_kind"] != "bill" or receipt["invoice_json"] or not receipt["total_from_lines"] or receipt["total_minor"] is None:
            return False
        from ..documents.donation_answers import standing  # donation_answers imports this module.
        corrections = [dict(row) for row in db.execute("SELECT value,previous,reason FROM record_corrections WHERE record_type='receipt' "
                                                       "AND record_id=? AND field='total' ORDER BY id", (receipt["id"],))]
        if standing(corrections):
            return False
        return db.execute("SELECT coalesce(sum(line_total_minor),0) FROM receipt_items WHERE receipt_id=?" + (" AND added_key IS NULL" if read_only else ""),
                          (receipt["id"],)).fetchone()[0] == receipt["total_minor"]

    def add_lines_to_counted_total(self, db, receipt_id):
        """After a reading and the corrections it re-applies: a bill that counts its lines' sum counts the lines you added too, so it stays the sum
        of every line. Only when the reading's own lines add up to its total (a line it kept, or a total you corrected, means no move)."""
        receipt = db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        added = db.execute("SELECT coalesce(sum(line_total_minor),0),count(*) FROM receipt_items WHERE receipt_id=? AND added_key IS NOT NULL", (receipt_id,)).fetchone()
        if added[1] and self.counts_lines_sum(db, receipt, read_only=True):
            db.execute("UPDATE receipts SET total_minor=total_minor+?,updated_at=? WHERE id=?", (added[0], now(), receipt_id))

    def add_item(self, receipt_id, key, values, reason=None):
        """Add a line the model missed to a receipt or bill: a row after the read lines and the first row of its chain, in one transaction. The
        page sends one key per opened form, so the same key again (a double click, a retry) adds nothing and answers with no correction ids.
        values: description, price, and for a receipt quantity, unit_price, product_code, tax_code and paid (its Paid, blank for worked out), for a bill line_holder."""
        self.check_added_key(key)
        with self.store.transaction():
            with self.store.connection() as db:
                receipt = self.lines_open(db, "receipt", receipt_id)
                if db.execute("SELECT 1 FROM record_corrections WHERE record_type='receipt' AND record_id=? AND field=?", (receipt_id, ADDED_LINE + key)).fetchone():
                    ids = []
                else:
                    ids = [self._add_item(db, receipt, key, values or {}, reason)]
        return {"record": self.record("receipt", receipt_id), "correction_ids": ids}

    def _add_item(self, db, receipt, key, values, reason):
        currency, bill, receipt_id = receipt["currency"], receipt["document_kind"] == "bill", receipt["id"]
        description, _ = self.item_value("description", values.get("description"), currency)
        if not str(values.get("price") or "").strip():
            raise ValueError("Enter the amount." if bill else "Enter the line total.")
        minor, _ = self._correction_value(db, "receipt_money", "price", values["price"], currency=currency)
        if minor <= 0:
            raise ValueError("Enter a positive amount; sale or return sets its direction.")
        holder = " ".join(str(values.get("line_holder") or "").split())
        quantity = unit = code = tax_code = paid = None
        if bill:
            if any(str(values.get(name) or "").strip() for name in ("quantity", "unit_price", "product_code", "tax_code", "paid")):
                raise ValueError("A bill's line takes a description, an amount and a line holder.")
            if len(holder) > 80:
                raise ValueError("Keep the line holder to 80 characters or fewer.")
        else:
            if holder:
                raise ValueError("A receipt's line has no line holder.")
            _, quantity = self.item_value("quantity", values.get("quantity"), currency)
            unit, _ = self.item_value("unit_price", values.get("unit_price"), currency)
            code, _ = self.item_value("product_code", values.get("product_code"), currency)
            tax_code, _ = self.item_value("tax_code", values.get("tax_code"), currency)
            paid, _ = self.item_value("paid", values.get("paid"), currency)
            if paid is not None:
                self.check_paid_offered(receipt)
        # A bill's line is a charge, as a reading stores a line that isn't a credit; a receipt's takes the receipt's direction (as a price correction's does).
        line_total = -minor if not bill and self.effective_receipt_direction(db, receipt) == "return" else minor
        counted = self.counts_lines_sum(db, receipt)
        item = {"description": description, "product_code": code, "quantity": quantity, "unit_price_minor": unit, "line_total_minor": line_total,
                "line_holder": holder or None, "line_kind": None, "line_type": None, "member_id": None, "tax_code": tax_code, "paid_minor": paid}
        self._insert_added_item(db, receipt, key, item)
        correction_id = self._write_added_chain(db, "receipt", receipt_id, key, None, self.added_line_json(item, currency), reason)
        self._move_counted_total(db, receipt, counted, line_total)  # A bill that counts its lines' sum keeps counting it (docs/money.md "Bills and their lines").
        self.refresh_splits(db, receipt_id)
        self.refresh_item_sum(db, receipt_id)
        if paid is not None:
            self.refuse_paid_problem(db, receipt_id)
        return correction_id

    def _insert_added_item(self, db, receipt, key, item):
        """The row of a line you add (or put back by Undo), after every other line, with its category by the rules that need no model
        (docs/money.md "Item categories and splits"): your earlier choice for the item from this seller (not read on a dining receipt),
        else the receipt's own where it counts under one category, else none. Its review status is the record's own."""
        bill = receipt["document_kind"] == "bill"
        merchant = db.execute("SELECT canonical_name FROM merchants WHERE id=?", (receipt["merchant_id"],)).fetchone() if receipt["merchant_id"] else None
        dining = not bill and receipt["receipt_kind"] == "dining"
        remembered = {} if dining or merchant is None else self.remembered_categories(db, merchant[0])
        category, category_source = remembered.get(normalize_name(item["description"])), "memory"
        if category is None and self.one_category(receipt):
            category, category_source = receipt["category"], "receipt"
        position = (db.execute("SELECT max(position) FROM receipt_items WHERE receipt_id=?", (receipt["id"],)).fetchone()[0] or 0) + 1
        db.execute("INSERT INTO receipt_items(receipt_id,position,description,product_code,quantity,unit_price_minor,line_total_minor,discount_minor,taxed,"
                   "line_holder,line_kind,line_type,details_json,tax_code,category,category_source,member_id,member_source,review_status,added_key,paid_minor,created_at,updated_at) "
                   "VALUES(?,?,?,?,?,?,?,NULL,NULL,?,?,?,NULL,?,?,?,?,?,?,?,?,?,?)",
                   (receipt["id"], position, item["description"], item["product_code"], item["quantity"], item["unit_price_minor"], item["line_total_minor"],
                    item["line_holder"], item["line_kind"], item["line_type"], item["tax_code"], category, category_source if category else None, item["member_id"],
                    "user" if item["member_id"] else None, receipt["review_status"], key, item.get("paid_minor"), now(), now()))
        if item["tax_code"]:
            self.refresh_taxed(db, receipt["id"])

    @staticmethod
    def _write_added_chain(db, record_type, record_id, key, previous, value, reason):
        """One row of a line's chain: the line (as JSON) before and after, None for no line. Read from the row as it stands, never copied from the chain."""
        return db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,resolved_issues_json,reason,actor,created_at) "
                          "VALUES(?,?,?,?,?,'[]',?,?,?)", (record_type, record_id, ADDED_LINE + key, value, previous, clean_reason(reason), actor.current(), now())).lastrowid

    def _move_counted_total(self, db, receipt, counted, delta):
        """A bill that counted its lines' sum before the change (asked then) keeps counting it: its total moves by the line's change."""
        if counted and delta:
            db.execute("UPDATE receipts SET total_minor=total_minor+?,updated_at=? WHERE id=?", (delta, now(), receipt["id"]))

    def _correct_added_item(self, db, receipt, item, changes, reason):
        """Correct a line you added from its row's Correct form (name, code, quantity, unit price, line total) with the read line's rules:
        one new version of its chain for the whole save."""
        currency, bill = receipt["currency"], receipt["document_kind"] == "bill"
        fields = {}
        for name, text in changes.items():
            if name == "price":
                if not str(text or "").strip():
                    raise ValueError("Enter the amount." if bill else "Enter the line total.")
                minor, shown = self._correction_value(db, "receipt_money", "price", text, currency=currency)
                if minor <= 0:
                    raise ValueError("Enter a positive amount; sale or return sets its direction.")
                fields[name] = shown
            else:  # A Paid left blank is worked out again (None).
                fields[name] = self.item_value(name, text, currency)[1]
        return self._set_added_item(db, receipt, item, fields, reason)

    def _set_added_item(self, db, receipt, item, fields, reason):
        """Write fields of a line you added (named as its chain keeps them: price and unit_price as decimal text, the rest as stored), then the
        chain's next version, a bill's counted total and the category splits. Returns the correction id."""
        currency = receipt["currency"]
        counted = self.counts_lines_sum(db, receipt)
        before = self.added_line_json(item, currency)
        sets = {}
        for name, value in fields.items():
            if name == "price":  # A receipt's line keeps the row's sign (the receipt's direction); a bill's is a charge.
                minor = abs(to_minor(value, currency))
                negative = receipt["document_kind"] != "bill" and (item["line_total_minor"] < 0 if item["line_total_minor"]
                                                                     else self.effective_receipt_direction(db, receipt) == "return")
                sets["line_total_minor"] = -minor if negative else minor
            elif name == "unit_price":
                sets["unit_price_minor"] = to_minor(value, currency) if value is not None else None
            elif name == "paid":  # A magnitude, as a read line's (split_inputs signs it).
                sets["paid_minor"] = abs(to_minor(value, currency)) if value is not None else None
            elif name == "member_id":
                sets.update(member_id=value, member_source="user" if value is not None else None)
            else:
                sets[name] = value
        if sets:
            db.execute(f"UPDATE receipt_items SET {','.join(f'{column}=?' for column in sets)},updated_at=? WHERE id=?", (*sets.values(), now(), item["id"]))
        if "tax_code" in sets:
            self.refresh_taxed(db, receipt["id"])
        changed = db.execute("SELECT * FROM receipt_items WHERE id=?", (item["id"],)).fetchone()
        correction_id = self._write_added_chain(db, "receipt", receipt["id"], item["added_key"], before, self.added_line_json(changed, currency), reason)
        self._move_counted_total(db, receipt, counted, changed["line_total_minor"] - item["line_total_minor"])
        self.refresh_splits(db, receipt["id"])
        self.refresh_item_sum(db, receipt["id"])
        return correction_id

    def _remove_added_item(self, db, receipt, item, reason):
        """Remove a line you added: its row goes, a lot of the household's detaches from it, and its chain gets a version with no line. Nothing is
        remembered in deleted_receipt_items: that suppresses a line a reading read."""
        counted = self.counts_lines_sum(db, receipt)
        previous = self.added_line_json(item, receipt["currency"])
        db.execute("DELETE FROM financial_evidence_links WHERE record_type='receipt_item' AND record_id=?", (item["id"],))
        db.execute("UPDATE inventory_lots SET position=NULL,updated_at=? WHERE receipt_id=? AND position=?", (now(), receipt["id"], item["position"]))
        db.execute("DELETE FROM receipt_items WHERE id=?", (item["id"],))
        correction_id = self._write_added_chain(db, "receipt", receipt["id"], item["added_key"], previous, None, reason)
        self._move_counted_total(db, receipt, counted, -item["line_total_minor"])
        self.refresh_splits(db, receipt["id"])
        self.refresh_item_sum(db, receipt["id"])
        return correction_id

    def _put_back_added_item(self, db, receipt, key, line, reason):
        """Undo of a removal: the line from its chain at the end, as a new row (a receipt's signed by its direction, a bill's a charge), with its
        category looked up again."""
        currency, bill = receipt["currency"], receipt["document_kind"] == "bill"
        minor = abs(to_minor(line["price"], currency))
        item = {"description": line["description"], "product_code": line["product_code"], "quantity": line["quantity"], "line_holder": line["line_holder"],
                "unit_price_minor": to_minor(line["unit_price"], currency) if line["unit_price"] is not None else None,
                "line_total_minor": -minor if not bill and self.effective_receipt_direction(db, receipt) == "return" else minor,
                "line_kind": line["line_kind"], "line_type": line["line_type"], "member_id": line["member_id"],
                "tax_code": line.get("tax_code"),
                "paid_minor": abs(to_minor(line["paid"], currency)) if line.get("paid") is not None else None}  # A chain written before Paid has none.
        counted = self.counts_lines_sum(db, receipt)
        self._insert_added_item(db, receipt, key, item)
        correction_id = self._write_added_chain(db, "receipt", receipt["id"], key, None, self.added_line_json(item, currency), reason)
        self._move_counted_total(db, receipt, counted, item["line_total_minor"])
        self.refresh_splits(db, receipt["id"])
        self.refresh_item_sum(db, receipt["id"])
        return correction_id

    def _undo_added_line(self, db, chosen):
        """Undo one version of a line's chain, then write the Undo as the next version: an add or a put-back is undone by removing the line, a
        removal by putting it back, a change by setting back only the fields that change changed (a field another path set since stays)."""
        record_type, record_id, key = chosen["record_type"], chosen["record_id"], chosen["field"][len(ADDED_LINE):]
        before, after = (json.loads(chosen[name]) if chosen[name] else None for name in ("previous", "value"))
        gone = ValueError("That line isn't there any more.")
        if record_type == "receipt":
            receipt = db.execute("SELECT * FROM receipts WHERE id=?", (record_id,)).fetchone()
            item = db.execute("SELECT * FROM receipt_items WHERE receipt_id=? AND added_key=?", (record_id, key)).fetchone()
            if after is None:
                if item is not None:
                    raise ValueError("It was changed again since; correct it instead.")
                self._put_back_added_item(db, receipt, key, before, UNDO_REASON)
            elif item is None:
                raise gone
            elif before is None:
                self._remove_added_item(db, receipt, item, UNDO_REASON)
            else:  # Both versions' names: a Paid is kept only while set, so either side may lack it.
                self._set_added_item(db, receipt, item, {name: before.get(name) for name in before.keys() | after.keys() if before.get(name) != after.get(name)},
                                     UNDO_REASON)
            return
        stub = db.execute("SELECT * FROM income_records WHERE id=?", (record_id,)).fetchone()
        line = db.execute("SELECT * FROM income_lines WHERE income_record_id=? AND added_key=?", (record_id, key)).fetchone()
        if after is None:
            if line is not None:
                raise ValueError("It was changed again since; correct it instead.")
            self._put_back_added_pay_line(db, stub, key, before, UNDO_REASON)
        elif line is None:
            raise gone
        elif before is None:
            self._remove_added_pay_line(db, stub, line, UNDO_REASON)
        else:
            self._set_added_pay_line(db, stub, line, {name: before[name] for name in before if before[name] != after[name]}, UNDO_REASON)

    @staticmethod
    def pay_line_json(line, currency):
        """A pay stub line as its chain keeps it: money as exact decimal text, as stored (an earnings amount keeps its sign)."""
        decimal = lambda minor: money(minor, currency)["decimal"] if minor is not None else None
        return json.dumps({"description": line["description"], "group": line["line_group"], "current": decimal(line["current_minor"]),
                           "ytd": decimal(line["ytd_minor"])}, sort_keys=True)

    def _correct_added_pay_line(self, db, line, changes, reason):
        """Correct a pay line you added from its row's Correct form (this period, year to date): one new version of its chain for the save."""
        stub = db.execute("SELECT * FROM income_records WHERE id=?", (line["income_record_id"],)).fetchone()
        fields = {name: self._correction_value(db, "money", name, text, currency=stub["currency"])[1] if str(text or "").strip() else None
                  for name, text in changes.items()}
        return self._set_added_pay_line(db, stub, line, fields, reason)

    def _set_added_pay_line(self, db, stub, line, fields, reason):
        """Write fields of a pay line you added (current and ytd as decimal text or None, description, group), by the reading's sign rule: earnings
        as entered, every other group a magnitude. At least one amount stays. Then the chain's next version."""
        currency = stub["currency"]
        group = fields.get("group", line["line_group"])
        sets = {}
        for name, value in fields.items():
            if name in ("current", "ytd"):
                minor = to_minor(value, currency) if value is not None else None
                sets[f"{name}_minor"] = abs(minor) if minor is not None and group != "earnings" else minor
            else:
                sets["line_group" if name == "group" else name] = value
        if all(sets.get(column, line[column]) is None for column in ("current_minor", "ytd_minor")):
            raise ValueError("Enter this period's amount, the year-to-date amount, or both.")
        before = self.pay_line_json(line, currency)
        if sets:
            db.execute(f"UPDATE income_lines SET {','.join(f'{column}=?' for column in sets)},updated_at=? WHERE id=?", (*sets.values(), now(), line["id"]))
        changed = db.execute("SELECT * FROM income_lines WHERE id=?", (line["id"],)).fetchone()
        return self._write_added_chain(db, "income_record", stub["id"], line["added_key"], before, self.pay_line_json(changed, currency), reason)

    def _remove_added_pay_line(self, db, stub, line, reason):
        previous = self.pay_line_json(line, stub["currency"])
        db.execute("DELETE FROM income_lines WHERE id=?", (line["id"],))
        return self._write_added_chain(db, "income_record", stub["id"], line["added_key"], previous, None, reason)

    def _put_back_added_pay_line(self, db, stub, key, line, reason):
        amounts = {name: to_minor(line[name], stub["currency"]) if line[name] is not None else None for name in ("current", "ytd")}
        self._insert_added_pay_line(db, stub["id"], key, line["description"], line["group"], amounts)
        added = db.execute("SELECT * FROM income_lines WHERE income_record_id=? AND added_key=?", (stub["id"], key)).fetchone()
        return self._write_added_chain(db, "income_record", stub["id"], key, None, self.pay_line_json(added, stub["currency"]), reason)

    @staticmethod
    def _insert_added_pay_line(db, income_id, key, description, group, amounts):
        """The row of a pay line you add (or put back by Undo), after every other line: category `other`, as the pay table's unnamed line."""
        position = (db.execute("SELECT max(position) FROM income_lines WHERE income_record_id=?", (income_id,)).fetchone()[0] or 0) + 1
        db.execute("INSERT INTO income_lines(income_record_id,position,description,line_group,category,current_minor,ytd_minor,locator_json,details_json,"
                   "added_key,created_at,updated_at) VALUES(?,?,?,?,'other',?,?,'{}',NULL,?,?,?)",
                   (income_id, position, description, group, amounts["current"], amounts["ytd"], key, now(), now()))

    def add_pay_line(self, income_id, key, values, reason=None):
        """Add a line the model missed to a pay stub: a row after the read lines and the first row of its chain, in one transaction. The same key
        again adds nothing and answers with no correction ids (as add_item). values: description, group, current, ytd (this period and year to
        date, at least one). Nothing printed on the stub is written."""
        self.check_added_key(key)
        with self.store.transaction():
            with self.store.connection() as db:
                stub = self.lines_open(db, "income_record", income_id)
                if db.execute("SELECT 1 FROM record_corrections WHERE record_type='income_record' AND record_id=? AND field=?", (income_id, ADDED_LINE + key)).fetchone():
                    ids = []
                else:
                    ids = [self._add_pay_line(db, stub, key, values or {}, reason)]
        return {**self.record("income_record", income_id), "correction_ids": ids}

    def _add_pay_line(self, db, stub, key, values, reason):
        currency, income_id = stub["currency"], stub["id"]
        description, _ = self.item_value("description", values.get("description"), currency)
        group = str(values.get("group") or "").strip()
        if group not in dict(paystub.GROUPS):
            raise ValueError("Choose the line's group: earnings, pre-tax deductions, taxes, post-tax deductions or paid by your employer.")
        amounts = {}
        for name in ("current", "ytd"):
            text = values.get(name)
            amounts[name] = self._correction_value(db, "money", name, text, currency=currency)[0] if str(text or "").strip() else None
        if amounts["current"] is None and amounts["ytd"] is None:
            raise ValueError("Enter this period's amount, the year-to-date amount, or both.")
        # As a reading stores a line: earnings keep their sign (a reversal is negative); every other group is a magnitude, so a tax typed
        # as "-12,000.00" still counts as taken from gross pay (the stub's gross - taken = net check).
        if group != "earnings":
            amounts = {name: abs(minor) if minor is not None else None for name, minor in amounts.items()}
        self._insert_added_pay_line(db, income_id, key, description, group, amounts)
        added = db.execute("SELECT * FROM income_lines WHERE income_record_id=? AND added_key=?", (income_id, key)).fetchone()
        return self._write_added_chain(db, "income_record", income_id, key, None, self.pay_line_json(added, currency), reason)

    @staticmethod
    def set_receipt_direction(db, receipt_id, direction):
        """Make a receipt a sale (amounts positive) or a return (negative), with its family share. An exchange's lines
        (some bought, some returned) keep their signs; a receipt whose lines all agree flips them too."""
        sign = -1 if direction == "return" else 1
        db.execute("UPDATE receipts SET subtotal_minor=?*abs(subtotal_minor),tax_minor=?*abs(tax_minor),tip_minor=?*abs(tip_minor),"
                   "total_minor=?*abs(total_minor),discount_minor=?*abs(discount_minor),updated_at=? WHERE id=?", (sign, sign, sign, sign, sign, now(), receipt_id))
        signs = {row[0] for row in db.execute("SELECT DISTINCT line_total_minor<0 FROM receipt_items WHERE receipt_id=? AND line_total_minor<>0",
                                              (receipt_id,))}
        if len(signs) <= 1:
            db.execute("UPDATE receipt_items SET line_total_minor=?*abs(line_total_minor),updated_at=? WHERE receipt_id=?", (sign, now(), receipt_id))
        db.execute("UPDATE record_shares SET share_minor=?*abs(share_minor),total_minor=?*abs(total_minor) WHERE record_type='receipt' AND record_id=?",
                   (sign, sign, receipt_id))

    @staticmethod
    def corrections(db, record_type, record_id):
        return [dict(row) for row in db.execute("SELECT field,value,previous,reason,actor,created_at FROM record_corrections WHERE record_type=? AND record_id=? ORDER BY id",
                                                (record_type, record_id))]

    @staticmethod
    def _merchant_name(db, merchant_id):
        row = db.execute("SELECT canonical_name FROM merchants WHERE id=?", (merchant_id,)).fetchone() if merchant_id else None
        return row[0] if row else None
