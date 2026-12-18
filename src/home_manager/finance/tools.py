"""Deterministic financial tools (spec section 11) over the canonical ledger.

SQL integer sums and Decimal do all arithmetic; nothing here calls a model. Results
carry provenance (record IDs, source documents) and explicit coverage, and never
invent values: a missing balance is reported as unavailable, not estimated. Amounts
are per currency; when more than one currency (or a foreign one) is involved, usd_total
adds them up from cached ECB rates (finance/fx.py) and says when it is partial.
Model-extracted rows count only once verified and are otherwise reported separately as pending review.
"""

from collections import defaultdict
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..core.categories import RECURRING_KINDS, monthly_equivalent
from ..core.money import currency_code, money, to_minor
from ..core.trace import NULL, figure, ref
from ..household.analysis import ANOMALY_TOOLS, ITEM_TOOLS, ItemAnalysisTools
from ..household.items import ItemLedger
from ..library import text_index
from .fx import REPORTING, EcbRates, FxError
from .ledger import (
    CHARGE_SHARE,
    CONFIRMED,
    COUNTABLE,
    HAS_SPLITS,
    PENDING,
    RECEIPT_SHARE,
    RECEIPT_SPENT,
    RECEIPT_SPLIT_CATEGORY,
    RECEIPT_SPLIT_SPENT,
    RECEIPT_SPLITS,
    SPENDING,
    SPLIT_CATEGORY,
    SPLIT_SPENT,
    STANDALONE_INCOME,
    STANDALONE_INCOME_MINOR,
    STANDALONE_RECEIPT,
    TRANSACTION_SPENT,
    TRANSACTION_SPLITS,
    TRANSACTION_TYPES,
    Ledger,
    in_categories,
    name_tokens,
    normalize_name,
    public_receipt,
)
from .provenance import light, verification_of
from .reconcile import RECEIPT_POSTING_DAYS, shift

SPENDING_TYPES = ",".join(f"'{kind}'" for kind in SPENDING)
# Interest is spending when charged (negative) and money in when earned (positive), as the tax year counts it (tax_year.py).
EARNED_INTEREST = "(t.transaction_type='interest' AND t.amount_minor>0)"
SPENT = f"(t.transaction_type IN ({SPENDING_TYPES}) AND NOT {EARNED_INTEREST})"
SPENT_OR_REFUND = f"(t.transaction_type IN ({SPENDING_TYPES},'refund') AND NOT {EARNED_INTEREST})"
REFUND = "t.transaction_type='refund'"
# Which rows a transaction query includes: counted totals, extracted rows awaiting review, or rejected rows.
STATUS_FILTERS = {"counted": COUNTABLE, "pending": PENDING, "rejected": "t.review_status='rejected'"}
TRANSACTION_SORTS = {"date_desc": "t.posted_date DESC,t.id DESC", "date_asc": "t.posted_date,t.id",
                     "amount_desc": "t.amount_minor DESC,t.id DESC", "amount_asc": "t.amount_minor,t.id",
                     "description": "normalized_name(t.description_raw),t.id"}
# The same orders for receipts, bills and pay stubs listed among transactions (get_transactions include_documents), and
# for sorting the two together: (key, newest or largest first).
DOCUMENT_SORTS = {"date_desc": "day DESC,record_id DESC", "date_asc": "day,record_id", "amount_desc": "amount_minor DESC,record_id DESC",
                  "amount_asc": "amount_minor,record_id", "description": "normalized_name(description),record_id"}
DOCUMENT_ORDER = {"date_desc": (lambda row: (row["posted_date"] or "", row["source"] == "transaction", row["id"] or row["record_id"]), True),
                  "date_asc": (lambda row: (row["posted_date"] or "", row["source"] != "transaction", row["id"] or row["record_id"]), False),
                  "amount_desc": (lambda row: (row["amount_minor"], row["id"] or row["record_id"]), True),
                  "amount_asc": (lambda row: (row["amount_minor"], row["id"] or row["record_id"]), False),
                  "description": (lambda row: (normalize_name(row["description_raw"] or ""), row["id"] or row["record_id"]), False)}
HAS_RECEIPT = "EXISTS(SELECT 1 FROM transaction_receipt_links l WHERE l.transaction_id=t.id AND l.review_status<>'rejected')"
# A receipt with no link to a charge that the user has not rejected.
UNLINKED_RECEIPT = "r.review_status<>'rejected' AND NOT EXISTS(SELECT 1 FROM transaction_receipt_links l WHERE l.receipt_id=r.id AND l.review_status<>'rejected')"
MAX_SERIES_MONTHS = 36
INFLOW = "t.amount_minor>0 AND t.transaction_type IN ('deposit','interest','other')"  # Money in, for cash flow.
# A spending-items row: one receipt item, a tip or other amount no item carries, or a whole charge or receipt.
ROW_KIND = "CASE WHEN s.id IS NULL THEN 'charge' WHEN s.receipt_item_id IS NULL THEN 'extra' ELSE 'item' END"
RECEIPT_NOTE = ("Spending counts card and bank lines plus approved receipts that no line has replaced yet (from_receipts, receipts). "
                "Refunds likewise count approved return receipts until their credit posts (refunds_from_receipts, return_receipts). "
                "When a statement line matches a receipt, the line counts instead, never both.")
PENDING_NOTE = "pending_review holds extracted lines awaiting review and statement lines waiting for you to reconcile their statement; they are not counted yet."
USD_NOTE = ("Each currency is totalled separately. usd_total, present when another currency is involved, adds them in USD: card and bank "
            "lines count as charged, other foreign amounts are converted line by line at cached ECB reference rates (rate_ids). "
            "status partial means some amounts could not be converted; they are listed under unresolved and left out of the USD figure.")


def iso(value):
    date.fromisoformat(value)
    if len(value) != 10:
        raise ValueError("Use YYYY-MM-DD dates.")
    return value


def month_index(value):
    year, month = map(int, value.split("-"))
    if not 1 <= month <= 12:
        raise ValueError("Use YYYY-MM months.")
    return year * 12 + month - 1


def month_label(index):
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def last_day(index):
    """ISO date of the last day of the month at this month index."""
    year, month = divmod(index + 1, 12)
    return (date(year, month + 1, 1) - timedelta(days=1)).isoformat()


def percent_change(before, after):
    """Exact percentage to one decimal place, or None when there is nothing to compare against."""
    return None if before == 0 else str((Decimal(after - before) * 100 / Decimal(before)).quantize(Decimal("0.1"), ROUND_HALF_EVEN))


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PeriodInput(ToolInput):
    start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    account_id: int | None = None

    @model_validator(mode="after")
    def ordered(self):
        if iso(self.start) > iso(self.end):
            raise ValueError("The period start must not be after its end.")
        return self


class CompareInput(ToolInput):
    first: PeriodInput
    second: PeriodInput


class SeriesInput(ToolInput):
    start_month: str = Field(pattern=r"^\d{4}-\d{2}$")
    end_month: str = Field(pattern=r"^\d{4}-\d{2}$")
    account_id: int | None = None

    @model_validator(mode="after")
    def bounded(self):
        months = month_index(self.end_month) - month_index(self.start_month) + 1
        if months < 1:
            raise ValueError("The first month must not be after the last.")
        if months > MAX_SERIES_MONTHS:
            raise ValueError(f"Choose at most {MAX_SERIES_MONTHS} months.")
        return self


class TransactionsInput(ToolInput):
    start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    account_id: int | None = None
    query: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, min_length=1, max_length=60, description="A category name, or 'uncategorized'.")
    transaction_types: list[Literal[*TRANSACTION_TYPES]] | None = Field(default=None, min_length=1, max_length=len(TRANSACTION_TYPES))  # type: ignore[valid-type]
    statuses: list[Literal[*STATUS_FILTERS]] | None = Field(default=None, min_length=1, max_length=len(STATUS_FILTERS),  # type: ignore[valid-type]
                                                           description="Defaults to counted rows, plus pending ones when include_pending is true.")
    include_pending: bool = False
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    categories: list[str] | None = Field(default=None, min_length=1, max_length=500)
    metric: Literal["spending", "inflow", "cashflow", "categories"] | None = None
    has_receipt: bool | None = None
    direction: Literal["out", "in", "all"] = Field(default="all", description="Money out, money in, or both.")
    include_documents: bool = Field(default=False, description="Also list receipts, bills and pay stubs that count on their own "
                                                               "because no card or bank line has replaced them yet.")
    sort: Literal[*TRANSACTION_SORTS] = "date_desc"  # type: ignore[valid-type]
    offset: int = Field(default=0, ge=0, le=1_000_000)
    limit: int = Field(default=200, ge=1, le=1000)


class SpendingItemsInput(ToolInput):
    start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    account_id: int | None = None
    category: str | None = Field(default=None, min_length=1, max_length=60, description="A category name, or 'uncategorized'.")
    categories: list[str] | None = Field(default=None, min_length=1, max_length=500)
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    query: str | None = Field(default=None, max_length=200, description="Words in the merchant, charge description or item name.")
    direction: Literal["out", "in", "all"] = Field(default="all", description="Money out (spending), money in (refunds and net pay), or both.")
    offset: int = Field(default=0, ge=0, le=1_000_000)
    limit: int = Field(default=200, ge=1, le=1000)


class AccountInput(ToolInput):
    account_id: int


class RecordInput(ToolInput):
    record_id: int


class AsOfInput(ToolInput):
    as_of: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    days: int = Field(default=30, ge=1, le=366)


class ReceiptSearchInput(ToolInput):
    merchant: str | None = Field(default=None, max_length=200)
    start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    amount: str | None = Field(default=None, max_length=50)
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")


class RateInput(ToolInput):
    currency: str = Field(pattern=r"^[A-Za-z]{3}$", description="ISO 4217 code of the amount to convert into USD.")
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="The purchase or transaction date.")


class ConvertInput(ToolInput):
    receipt_id: int = Field(ge=1)
    rate_id: str = Field(max_length=40, description="The rate_id lookup_exchange_rate returned for this receipt's currency and date.")


class EmptyInput(ToolInput):
    pass


class TaxYearInput(ToolInput):
    year: int | None = Field(default=None, ge=2000, le=2100, description="The tax year; omit for this year.")


class RecurringInput(ToolInput):
    kind: Literal[*RECURRING_KINDS] | None = Field(default=None, description="Only bills (important to the user) or only subscriptions.")  # type: ignore[valid-type]


class BudgetInput(ToolInput):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    as_of: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="The day pace is measured at; defaults to today.")


class InventoryInput(ToolInput):
    query: str | None = Field(default=None, max_length=100, description="Product name, brand or category words; omit for everything in stock.")
    include_closed: bool = Field(default=False, description="Also list items marked finished or thrown out.")


# The classifier's document types (documents/extraction.py DOCUMENT_TYPES; a test keeps them equal).
DOCUMENT_TYPES = ("receipt", "bank_statement", "credit_card_statement", "bill", "paystub", "employment_document", "investment_statement",
                  "investment_confirmation", "investment_tax_form", "loan_document", "insurance_document", "housing_document", "tax_document", "unknown")


class DocumentSearchInput(ToolInput):
    query: str = Field(min_length=1, max_length=200, description="Words printed in the document, like 'deductible' or 'early termination'. "
                                                                 "Every word must appear in a passage; use few, distinctive words.")
    document_type: Literal[*DOCUMENT_TYPES] | None = Field(default=None, description="Only documents of this type.")  # type: ignore[valid-type]
    limit: int = Field(default=6, ge=1, le=8, description="How many passages.")


class DocumentTextInput(ToolInput):
    document_id: int
    around_line: str | None = Field(default=None, max_length=40, description="A line_id from search_documents; omit to read from the start.")
    lines: int = Field(default=30, ge=5, le=40)


def scope_of(start, end, account_id):
    """SQL predicate and parameters for a posted-date period, optionally one account."""
    scope, params = "t.posted_date BETWEEN ? AND ?", [start, end]
    if account_id is not None:
        scope, params = scope + " AND t.account_id=?", [*params, account_id]
    return scope, params


def category_ref(start, end, currency, category, account_id=None):
    """The trace of one category's counted spending (finance/traces.py spending_category)."""
    return ref("spending.category", start=start, end=end, currency=currency, category=category, account_id=account_id)


def change_ref(name, value, currency, **more):
    """The trace of a change between two periods (finance/traces.py spending_change, spending_net_change): second minus
    first. None when they're for different accounts, which the traces don't compare."""
    if value.first.account_id != value.second.account_id:
        return None
    return ref(name, start=value.second.start, end=value.second.end, before_start=value.first.start, before_end=value.first.end,
               currency=currency, account_id=value.second.account_id, **more)


def totals_view(currency, bucket):
    """from_receipts is the part of spending that only receipts show so far; the rest is card and bank lines."""
    return {"currency": currency, "spending": money(bucket["spending"], currency), "refunds": money(bucket["refunds"], currency),
            "net_spending": money(bucket["spending"] - bucket["refunds"], currency), "transactions": bucket["transactions"],
            "from_receipts": money(bucket["from_receipts"], currency), "receipts": bucket["receipts"],
            "refunds_from_receipts": money(bucket["refunds_from_receipts"], currency), "return_receipts": bucket["return_receipts"]}


class FinanceTools(ItemAnalysisTools):
    # The app sets this to its Tax Zen status (app/manager.py tax_zen_status): the return needs settings and tables, not
    # just this store.
    tax_status = None

    def __init__(self, store):
        self.store, self.ledger, self.rates = store, Ledger(store), EcbRates(store)

    def get_tax_zen_status(self, value):
        """Tax Zen as the deterministic engines worked it out (finance/tax_zen.py); explain it, never recompute it."""
        if self.tax_status is None:
            raise ValueError("Tax Zen isn't available here.")
        return self.tax_status(value.year or date.today().year)

    @contextmanager
    def connection(self):
        # The merchant-key normalizer is the same function the ledger uses to write keys.
        with self.store.connection() as db:
            db.create_function("normalized_name", 1, normalize_name, deterministic=True)
            yield db

    def query(self, sql, params=()):
        with self.connection() as db:
            return [dict(row) for row in db.execute(sql, params)]

    # Accounts -----------------------------------------------------------------

    def get_accounts(self, _=None):
        accounts = []
        for account in self.ledger.accounts():
            coverage = self.query(f"SELECT min(t.posted_date) AS first,max(t.posted_date) AS last,count(*) AS transactions FROM transactions t WHERE t.account_id=? AND {COUNTABLE}",
                                  (account["id"],))[0]
            with self.connection() as db:
                clash = self.ledger.institution_clash(db, account)
            accounts.append({**account, "coverage": coverage, "balance": self.get_account_balance(AccountInput(account_id=account["id"]))["balance"],
                             "institution_clash": clash})
        return {"accounts": accounts}

    def get_account_balance(self, value, recorder=NULL):
        account = self.ledger.account(value.account_id)
        rows = self.query("SELECT id,period_end,closing_balance_minor,statement_balance_minor,review_status,review_source FROM statements WHERE account_id=? "
                          "AND review_status<>'rejected' AND period_end IS NOT NULL ORDER BY period_end DESC LIMIT 1", (account["id"],))
        if not rows or (rows[0]["closing_balance_minor"] is None and rows[0]["statement_balance_minor"] is None):
            return {"account_id": account["id"], "balance": None,
                    "note": "No statement balance is available. A current balance is not calculated from partial transaction history."}
        row = rows[0]
        closing = row["closing_balance_minor"] is not None
        amount = row["closing_balance_minor"] if closing else row["statement_balance_minor"]
        if recorder.live:
            label = f"{'Closing' if closing else 'Statement'} balance on the statement ending {row['period_end']}"
            recorder.add(label, amount, account["currency"])
            recorder.input(f"statement:{row['id']}", label, amount, account["currency"], light("statement", row["id"]), verification_of(row))
        return {"account_id": account["id"], "balance": {**figure(amount, account["currency"], ref("account.balance", account_id=account["id"])), "as_of": row["period_end"],
                "days_old": (date.today() - date.fromisoformat(row["period_end"])).days, "statement_id": row["id"], "review_status": row["review_status"],
                "meaning": "amount owed" if account["account_type"] == "credit_card" else "account balance"},
                "note": "Statement balance as of its period end, not a live balance."}

    # Transactions ---------------------------------------------------------------

    def get_transactions(self, value):
        statuses = value.statuses or (["counted", "pending"] if value.include_pending else ["counted"])
        clauses = ["(" + " OR ".join(f"({STATUS_FILTERS[status]})" for status in statuses) + ")"]
        params = []
        for column, operator, item in (("t.posted_date", ">=", value.start), ("t.posted_date", "<=", value.end), ("t.account_id", "=", value.account_id)):
            if item is not None:
                clauses.append(f"{column}{operator}?")
                params.append(item)
        if value.category:
            clauses.append(in_categories(1))
            params += [" ".join(value.category.split()).lower()] * 2
        if value.currency:
            clauses.append("t.currency=?")
            params.append(currency_code(value.currency))
        if value.categories:
            clauses.append(in_categories(len(value.categories)))
            params += value.categories * 2
        if value.metric:
            spending = SPENT_OR_REFUND
            inflow = "(t.amount_minor>0 AND t.transaction_type IN ('deposit','interest','other'))"
            clauses.append({"spending": spending, "inflow": inflow, "cashflow": f"({spending} OR {inflow})",
                            "categories": spending}[value.metric])
        if value.transaction_types:
            clauses.append(f"t.transaction_type IN ({','.join('?' * len(value.transaction_types))})")
            params += value.transaction_types
        if value.has_receipt is not None:
            clauses.append(HAS_RECEIPT if value.has_receipt else f"NOT {HAS_RECEIPT}")
        if value.direction != "all":
            clauses.append("t.amount_minor<0" if value.direction == "out" else "t.amount_minor>0")
        # Every query word must appear in the description or the merchant's name, compared as merchant keys.
        for token in normalize_name(value.query).split() if value.query else []:
            clauses.append("instr(' '||normalized_name(t.description_raw||' '||coalesce(m.canonical_name,''))||' ',?)>0")
            params.append(f" {token} ")
        tables = "FROM transactions t JOIN accounts a ON a.id=t.account_id LEFT JOIN merchants m ON m.id=t.merchant_id "
        where = "WHERE " + " AND ".join(clauses)
        # The matched receipt (confirmed or proposed, the earliest if several), with the document to open for it.
        receipt = ("LEFT JOIN transaction_receipt_links l ON l.id=(SELECT min(k.id) FROM transaction_receipt_links k WHERE k.transaction_id=t.id "
                   "AND k.review_status<>'rejected') LEFT JOIN receipts r ON r.id=l.receipt_id ")
        documents = self._documents_wanted(value)
        # Page through the merged list: each source is asked for the rows up to this page's end, then they are sorted together.
        fetch = value.offset + value.limit if documents else value.limit
        with self.connection() as db:
            total = db.execute("SELECT count(*) " + tables + where, params).fetchone()[0]
            rows = [dict(row) for row in db.execute(
                "SELECT 'transaction' AS source,t.*,a.display_name AS account,m.canonical_name AS merchant,l.receipt_id,l.review_status AS receipt_link_status,"
                f"r.document_id AS receipt_document_id,r.document_kind AS receipt_kind,{HAS_SPLITS} AS split_by_items,{CHARGE_SHARE} AS shared_part_minor,"
                f"(SELECT k.income_record_id FROM transaction_income_links k WHERE k.transaction_id=t.id AND k.review_status<>'rejected' ORDER BY k.id LIMIT 1) AS income_record_id "
                + tables + receipt + where + f" ORDER BY {TRANSACTION_SORTS[value.sort]} LIMIT ? OFFSET ?",
                [*params, fetch, 0 if documents else value.offset])]
            # In and out of what counts: a shared charge counts this person's part; transfers and card payments are neither.
            sums = [dict(row) for row in db.execute(
                f"SELECT t.currency,coalesce(-{CHARGE_SHARE},t.amount_minor) AS signed " + tables + where
                + f" AND {COUNTABLE} AND t.transaction_type NOT IN ('transfer','payment')", params)]
            if documents:
                found, count, signed = self._document_rows(db, value, fetch)
                rows, total, sums = rows + found, total + count, sums + signed
        if documents:
            key, backwards = DOCUMENT_ORDER[value.sort]
            rows = sorted(rows, key=key, reverse=backwards)[value.offset:value.offset + value.limit]
        totals: dict = defaultdict(lambda: [0, 0])
        for row in sums:
            totals[row["currency"]][0 if row["signed"] > 0 else 1] += abs(row["signed"])
        # shared_part: a charge matched to a receipt the family shared counts only this person's part of it.
        return {"transactions": [{**row, "amount": money(row["amount_minor"], row["currency"]),
                                  "shared_part": money(row["shared_part_minor"], row["currency"]) if row["shared_part_minor"] is not None else None,
                                  "counted": row["source"] != "transaction" or row["review_status"] != "rejected" and (row["origin"] != "extraction" or row["review_status"] == "verified")}
                                 for row in rows],
                "total_matching": total, "offset": value.offset, "limit": value.limit,
                "totals": [{"currency": currency, "in": money(amounts[0], currency), "out": money(amounts[1], currency),
                            "net": money(amounts[0] - amounts[1], currency)} for currency, amounts in sorted(totals.items())],
                "notes": ["totals add up what counts among the matching rows: money in, money out and the difference. Transfers, card payments "
                          "and rows still waiting for review aren't counted."]}

    @staticmethod
    def _documents_wanted(value):
        """Whether a transactions list also takes receipts, bills and pay stubs that count on their own: asked for, and
        no filter that only a card or bank line can meet (an account, a type, a receipt match, a status other than counted)."""
        return (value.include_documents and value.account_id is None and not value.transaction_types and value.has_receipt is None
                and (value.statuses is None or "counted" in value.statuses))

    def _document_rows(self, db, value, limit):
        """([rows], count, [{currency, signed}]) of receipts, bills and pay stubs that count on their own, shaped like
        transaction rows (source receipt, bill or paystub; id None, record_id the record's) and filtered like them."""
        dated, params = "", []
        receipts, stubs = value.metric != "inflow", value.metric in (None, "inflow", "cashflow") and not (value.category or value.categories)
        for bound, operator in ((value.start, ">="), (value.end, "<=")):
            if bound:
                dated += f" AND day{operator}?"
                params.append(bound)
        parts, part_params = [], []
        if receipts:
            wanted = [" ".join(value.category.split()).lower()] if value.category else value.categories or []
            in_category = ""
            if wanted:
                marks = ",".join("?" * len(wanted))
                in_category = (f" AND (EXISTS(SELECT 1 FROM category_splits s WHERE s.receipt_id=r.id AND s.transaction_id IS NULL AND s.category IN ({marks})) "
                               f"OR NOT EXISTS(SELECT 1 FROM category_splits s WHERE s.receipt_id=r.id AND s.transaction_id IS NULL) "
                               f"AND coalesce(r.category,'uncategorized') IN ({marks}))")
                part_params += wanted * 2
            parts.append(f"SELECT CASE r.document_kind WHEN 'bill' THEN 'bill' ELSE 'receipt' END AS source,r.id AS record_id,r.purchase_date AS day,"
                         f"coalesce(m.canonical_name,'Unknown merchant') AS merchant,coalesce(r.description,m.canonical_name,'Unknown merchant') AS description,"
                         f"-{RECEIPT_SPENT} AS signed,"
                         f"-r.total_minor AS amount_minor,r.currency,r.review_status,r.document_id,r.category,r.due_date,{RECEIPT_SHARE} AS shared_part_minor,"
                         "EXISTS(SELECT 1 FROM category_splits s WHERE s.receipt_id=r.id AND s.transaction_id IS NULL AND s.receipt_item_id IS NOT NULL) AS split_by_items "
                         f"FROM receipts r LEFT JOIN merchants m ON m.id=r.merchant_id WHERE {STANDALONE_RECEIPT}{in_category}")
        if stubs:
            parts.append(f"SELECT 'paystub',i.id,i.pay_date,coalesce(m.canonical_name,'Pay stub'),'Net pay',{STANDALONE_INCOME_MINOR},{STANDALONE_INCOME_MINOR},i.currency,"
                         f"i.review_status,i.document_id,NULL,NULL,NULL,0 FROM income_records i LEFT JOIN merchants m ON m.id=i.payer_merchant_id WHERE {STANDALONE_INCOME}")
        if not parts:
            return [], 0, []
        clauses = "WHERE 1=1" + dated
        if value.currency:
            clauses += " AND currency=?"
            params.append(currency_code(value.currency))
        if value.direction != "all":
            clauses += " AND signed<0" if value.direction == "out" else " AND signed>0"
        for token in normalize_name(value.query).split() if value.query else []:
            clauses += " AND instr(' '||normalized_name(merchant||' '||description)||' ',?)>0"
            params.append(f" {token} ")
        union = f"SELECT * FROM ({' UNION ALL '.join(parts)}) {clauses}"
        every = [*part_params, *params]
        count = db.execute(f"SELECT count(*) FROM ({union})", every).fetchone()[0]
        signed = [{"currency": row[0], "signed": row[1]} for row in db.execute(f"SELECT currency,signed FROM ({union})", every)]
        rows = []
        for row in db.execute(f"{union} ORDER BY {DOCUMENT_SORTS[value.sort]} LIMIT ?", [*every, limit]):
            row = dict(row)
            rows.append({"source": row["source"], "id": None, "record_id": row["record_id"], "posted_date": row["day"], "transaction_date": None,
                         "description_raw": row["description"], "merchant": row["merchant"], "amount_minor": row["amount_minor"],
                         "signed_minor": row["signed"], "currency": row["currency"], "account": None, "account_id": None,
                         "transaction_type": "deposit" if row["source"] == "paystub" else "refund" if row["signed"] > 0 else "purchase",
                         "review_status": row["review_status"], "origin": "document", "category": row["category"],
                         "receipt_id": row["record_id"] if row["source"] != "paystub" else None, "receipt_document_id": row["document_id"],
                         "document_id": row["document_id"], "due_date": row["due_date"], "split_by_items": bool(row["split_by_items"]),
                         "shared_part_minor": row["shared_part_minor"], "income_record_id": row["record_id"] if row["source"] == "paystub" else None})
        return rows, count, signed

    # Spending -----------------------------------------------------------------

    def _totals(self, start, end, account_id, by_month=False, recorder=NULL, refunds_only=False):
        """Counted spending and refunds keyed by (month or None, currency). Spending includes receipts no card or
        bank line has replaced yet (also reported as from_receipts), and refunds include return receipts no credit has
        replaced yet (refunds_from_receipts), unless one account is asked for. A live recorder (core/trace.py) gets each
        currency's steps and every line counted, from the same conditions; refunds_only: just the refunds' (finance/traces.py
        spending_refunds)."""
        scope, params = scope_of(start, end, account_id)
        month = "substr(t.posted_date,1,7)" if by_month else "NULL"
        totals = defaultdict(lambda: {"spending": 0, "refunds": 0, "transactions": 0, "from_receipts": 0, "receipts": 0,
                                      "refunds_from_receipts": 0, "return_receipts": 0})
        # A charge or refund matched to a shared receipt counts this person's part of it (TRANSACTION_SPENT): money out
        # is negative here, a refund positive.
        charged = f"-{TRANSACTION_SPENT}"
        for row in self.query(f"SELECT {month} AS month,t.currency,t.transaction_type='refund' AS refund,sum({charged}) AS total,count(*) AS count "
                              f"FROM transactions t WHERE {COUNTABLE} AND {scope} AND {SPENT_OR_REFUND} GROUP BY 1,2,3", params):
            bucket = totals[(row["month"], row["currency"])]
            if row["refund"]:
                bucket["refunds"] += row["total"]
            else:
                bucket["spending"] -= row["total"]
            bucket["transactions"] += row["count"]
        if account_id is None:
            month = "substr(r.purchase_date,1,7)" if by_month else "NULL"
            for row in self.query(f"SELECT {month} AS month,r.currency,r.total_minor<0 AS refund,sum({RECEIPT_SPENT}) AS total,count(*) AS count FROM receipts r "
                                  f"WHERE {STANDALONE_RECEIPT} AND r.purchase_date BETWEEN ? AND ? GROUP BY 1,2,3", (start, end)):
                bucket = totals[(row["month"], row["currency"])]
                if row["refund"]:  # A return receipt: money back until the card or bank credit replaces it.
                    bucket["refunds"] -= row["total"]
                    bucket["refunds_from_receipts"] -= row["total"]
                    bucket["return_receipts"] += row["count"]
                else:
                    bucket["spending"] += row["total"]
                    bucket["from_receipts"] += row["total"]
                    bucket["receipts"] += row["count"]
        if recorder.live and not by_month:
            self._record_totals(start, end, account_id, charged, totals, recorder, refunds_only)
        return totals

    def _record_totals(self, start, end, account_id, charged, totals, recorder, refunds_only=False):
        """_totals' steps per currency, and each line it counted, read with the same conditions."""
        scope, params = scope_of(start, end, account_id)
        for (_, currency), bucket in sorted(totals.items(), key=lambda item: item[0][1]):
            if refunds_only:
                recorder.step("Card and bank refunds", "+", bucket["refunds"] - bucket["refunds_from_receipts"], currency)
                if account_id is None and bucket["return_receipts"]:
                    recorder.step("Return receipts no card or bank credit has replaced", "+", bucket["refunds_from_receipts"], currency,
                                  count=bucket["return_receipts"])
                continue
            charges = bucket["spending"] - bucket["from_receipts"]
            recorder.step("Card and bank charges", "+", charges, currency, count=bucket["transactions"])
            if account_id is None:
                recorder.step("Receipts no card or bank charge has replaced", "+", bucket["from_receipts"], currency, count=bucket["receipts"])
            recorder.step("Refunds", "−", bucket["refunds"] - bucket["refunds_from_receipts"], currency)
            if account_id is None and bucket["return_receipts"]:
                recorder.step("Return receipts no card or bank credit has replaced", "−", bucket["refunds_from_receipts"], currency,
                              count=bucket["return_receipts"])
        for row in self.query(f"SELECT t.id,t.posted_date,coalesce(m.canonical_name,t.description_raw) AS name,t.currency,t.transaction_type,"
                              f"{charged} AS amount,t.origin,t.review_status,t.review_source FROM transactions t LEFT JOIN merchants m ON m.id=t.merchant_id "
                              f"WHERE {COUNTABLE} AND {scope} AND {REFUND if refunds_only else SPENT_OR_REFUND} "
                              "ORDER BY t.posted_date,t.id", params):
            refund = row["transaction_type"] == "refund"
            recorder.input(f"transaction:{row['id']}", f"{'Refund · ' if refund else ''}{row['name']} · {row['posted_date']}",
                           row["amount"] if refund else -row["amount"], row["currency"],
                           light("transaction", row["id"], row["origin"]), verification_of(row))
        if account_id is None:
            for row in self.query(f"SELECT r.id,r.purchase_date,coalesce(m.canonical_name,'Unknown merchant') AS name,r.currency,{RECEIPT_SPENT} AS amount,"
                                  f"r.review_status,r.review_source FROM receipts r LEFT JOIN merchants m ON m.id=r.merchant_id "
                                  f"WHERE {STANDALONE_RECEIPT} AND r.purchase_date BETWEEN ? AND ?{' AND r.total_minor<0' if refunds_only else ''} "
                                  "ORDER BY r.purchase_date,r.id", (start, end)):
                refund = row["amount"] < 0
                recorder.input(f"receipt:{row['id']}", f"{'Return receipt' if refund else 'Receipt'} · {row['name']} · {row['purchase_date']}",
                               -row["amount"] if refund else row["amount"], row["currency"], light("receipt", row["id"]), verification_of(row))

    def _pending(self, scope, params, by_month=False):
        month = "substr(t.posted_date,1,7)" if by_month else "NULL"
        return self.query(f"SELECT {month} AS month,t.currency,-sum(t.amount_minor) AS total,count(*) AS count FROM transactions t WHERE {PENDING} AND {scope} "
                          f"AND {SPENT} GROUP BY 1,2", params)

    def _coverage(self, scope, params, account_id=None):
        return self.query(f"SELECT a.id AS account_id,a.display_name,min(t.posted_date) AS first,max(t.posted_date) AS last,count(t.id) AS transactions "
                          f"FROM accounts a LEFT JOIN transactions t ON t.account_id=a.id AND {COUNTABLE} AND {scope} WHERE {CONFIRMED} "
                          + ("AND a.id=? " if account_id is not None else "") + "GROUP BY a.id ORDER BY a.id",
                          [*params, account_id] if account_id is not None else params)

    def _net_by_currency(self, start, end, account_id):
        return {currency: bucket["spending"] - bucket["refunds"] for (_, currency), bucket in self._totals(start, end, account_id).items()}

    def _foreign_lines(self, start, end, account_id):
        """(date, currency, net spending) of every counted non-USD line _totals adds up, one per charge, refund or receipt.
        A line is dated by its transaction date when it has one, else its posted date."""
        scope, params = scope_of(start, end, account_id)
        rows = self.query(f"SELECT coalesce(t.transaction_date,t.posted_date) AS day,t.currency,{TRANSACTION_SPENT} AS net "
                          f"FROM transactions t WHERE {COUNTABLE} AND {scope} AND t.currency<>? "
                          f"AND {SPENT_OR_REFUND}", [*params, REPORTING])
        if account_id is None:
            rows += self.query(f"SELECT r.purchase_date AS day,r.currency,{RECEIPT_SPENT} AS net FROM receipts r WHERE {STANDALONE_RECEIPT} "
                               "AND r.purchase_date BETWEEN ? AND ? AND r.currency<>?", (start, end, REPORTING))
        return [(row["day"], row["currency"], row["net"]) for row in rows]

    def _usd_total(self, start, end, account_id, net_by_currency, always=False, recorder=NULL):
        """The period's net spending in USD when anything but USD is involved, else None (USD alone needs no rates)."""
        if set(net_by_currency) <= {REPORTING} and not always:
            return None
        result = self.rates.consolidate([("", REPORTING, net_by_currency.get(REPORTING, 0)), *self._foreign_lines(start, end, account_id)], recorder=recorder)
        usd = result.pop("usd")
        return {"net": figure(usd["minor"], REPORTING, ref("spending.usd", start=start, end=end, account_id=account_id)), **result}

    def get_spending(self, value):
        scope, params = scope_of(value.start, value.end, value.account_id)
        totals = self._totals(value.start, value.end, value.account_id)
        excluded = self.query(f"SELECT count(*) AS count FROM transactions t WHERE {COUNTABLE} AND {scope} AND t.transaction_type IN ('transfer','payment')", params)[0]["count"]
        net = {currency: bucket["spending"] - bucket["refunds"] for (_, currency), bucket in totals.items()}
        rows = [totals_view(currency, bucket) for (_, currency), bucket in sorted(totals.items())]
        for row in rows:  # Net spending and refunds are figures: each breakdown is GET /api/traces/{trace} (finance/traces.py).
            row["net_spending"]["trace"] = ref("spending.net", start=value.start, end=value.end, currency=row["currency"], account_id=value.account_id)
            row["refunds"]["trace"] = ref("spending.refunds", start=value.start, end=value.end, currency=row["currency"], account_id=value.account_id)
        return {"period": {"start": value.start, "end": value.end},
                "by_currency": rows,
                "usd_total": self._usd_total(value.start, value.end, value.account_id, net),
                "pending_review": [{"currency": row["currency"], "amount": money(row["total"], row["currency"]), "transactions": row["count"]}
                                   for row in self._pending(scope, params)],
                "excluded_transfers_and_card_payments": excluded, "coverage": self._coverage(scope, params, value.account_id),
                "notes": [RECEIPT_NOTE if value.account_id is None else "Totals cover only this account's imported or verified transactions.",
                          PENDING_NOTE, USD_NOTE]}

    def spending_series(self, value):
        """Monthly counted spending per currency, in one grouped query. Months without data are listed empty."""
        first, last = month_index(value.start_month), month_index(value.end_month)
        months = [month_label(index) for index in range(first, last + 1)]
        scope, params = scope_of(months[0] + "-01", last_day(last), value.account_id)
        totals, pending = self._totals(months[0] + "-01", last_day(last), value.account_id, by_month=True), defaultdict(list)
        for row in self._pending(scope, params, by_month=True):
            pending[row["month"]].append({"currency": row["currency"], "amount": money(row["total"], row["currency"]), "transactions": row["count"]})
        return {"months": [{"month": key, "by_currency": [totals_view(currency, bucket) for (item, currency), bucket in sorted(totals.items()) if item == key],
                            "pending_review": pending[key]} for key in months],
                "coverage": self._coverage(scope, params, value.account_id),
                "notes": [RECEIPT_NOTE if value.account_id is None else "Each month counts only this account's imported or verified transactions.",
                          "Months with no rows have no totals.", "Each currency is totalled separately; no conversion was applied."]}

    def _category_totals(self, start, end, account_id, recorder=NULL, only=None):
        """(currency, category) -> (spending net of refunds, count), with receipts no line has replaced unless one account is asked for.
        A charge or receipt with categorised items is divided by item category (finance/splits.py); count is the
        number of charges and receipts with spending in the category. A live recorder gets the steps and lines of one
        (currency, category), only (finance/traces.py spending_category)."""
        scope, params = scope_of(start, end, account_id)
        totals = defaultdict(lambda: [0, 0])
        rows = self.query(f"SELECT t.currency,{SPLIT_CATEGORY} AS category,sum({SPLIT_SPENT}) AS total,count(DISTINCT t.id) AS count "
                          f"FROM transactions t {TRANSACTION_SPLITS} WHERE {COUNTABLE} AND {scope} AND {SPENT_OR_REFUND} "
                          "GROUP BY 1,2", params)
        if account_id is None:
            rows += self.query(f"SELECT r.currency,{RECEIPT_SPLIT_CATEGORY} AS category,sum({RECEIPT_SPLIT_SPENT}) AS total,count(DISTINCT r.id) AS count "
                               f"FROM receipts r {RECEIPT_SPLITS} WHERE {STANDALONE_RECEIPT} AND r.purchase_date BETWEEN ? AND ? GROUP BY 1,2", (start, end))
        for row in rows:
            totals[(row["currency"], row["category"])][0] += row["total"]
            totals[(row["currency"], row["category"])][1] += row["count"]
        if recorder.live and only in totals:
            self._record_category(start, end, account_id, only, recorder)
        return {key: tuple(value) for key, value in totals.items()}

    def _record_category(self, start, end, account_id, only, recorder):
        """_category_totals' steps and lines for one (currency, category): each charge's or receipt's share in it."""
        currency, category = only
        scope, params = scope_of(start, end, account_id)
        charges = self.query(f"SELECT t.id,t.posted_date AS day,coalesce(m.canonical_name,t.description_raw) AS name,sum({SPLIT_SPENT}) AS amount,"
                             f"count(s.id) AS parts,t.origin,t.review_status,t.review_source FROM transactions t LEFT JOIN merchants m ON m.id=t.merchant_id "
                             f"{TRANSACTION_SPLITS} WHERE {COUNTABLE} AND {scope} AND {SPENT_OR_REFUND} AND t.currency=? "
                             f"AND {SPLIT_CATEGORY}=? GROUP BY t.id ORDER BY t.posted_date,t.id", [*params, currency, category])
        receipts = [] if account_id is not None else self.query(
            f"SELECT r.id,r.purchase_date AS day,coalesce(m.canonical_name,'Unknown merchant') AS name,sum({RECEIPT_SPLIT_SPENT}) AS amount,count(s.id) AS parts,"
            f"r.review_status,r.review_source FROM receipts r LEFT JOIN merchants m ON m.id=r.merchant_id {RECEIPT_SPLITS} WHERE {STANDALONE_RECEIPT} "
            f"AND r.purchase_date BETWEEN ? AND ? AND r.currency=? AND {RECEIPT_SPLIT_CATEGORY}=? GROUP BY r.id ORDER BY r.purchase_date,r.id", (start, end, currency, category))
        recorder.add("Card and bank charges in the category, less refunds", sum(row["amount"] for row in charges), currency, count=len(charges))
        if account_id is None:
            recorder.add("Receipts no card or bank line has replaced (returns negative)", sum(row["amount"] for row in receipts), currency, count=len(receipts))
        for kind, rows in (("transaction", charges), ("receipt", receipts)):
            for row in rows:
                # A charge or receipt divided by item category counts only its items' share here (finance/splits.py).
                trace = (ref("split.receipt", receipt_id=row["id"]) if kind == "receipt" else ref("split.charge", transaction_id=row["id"])) if row["parts"] else None
                recorder.input(f"{kind}:{row['id']}", f"{'Receipt · ' if kind == 'receipt' else ''}{row['name']} · {row['day']}"
                               + (" · its share" if row["parts"] else ""), row["amount"], currency,
                               light(kind, row["id"], row.get("origin")), verification_of(row), trace=trace)

    def _merchant_totals(self, start, end, account_id, recorder=NULL, only=None):
        """{(currency, merchant): (spent minor, count)}: counted spending by merchant, the one definition behind top merchants
        and spending anomalies. Charges by their spent amount (refunds net), plus receipts no statement line has replaced;
        the merchant is its first three normalized words. A live recorder gets the steps and lines of one (currency,
        merchant), only (finance/traces.py spending_merchant)."""
        scope, params = scope_of(start, end, account_id)
        merchants = defaultdict(lambda: [0, 0])
        rows = self.query(f"SELECT 'transaction' AS kind,t.id,t.posted_date AS day,t.transaction_type='refund' AS refund,t.currency,"
                          f"coalesce(m.canonical_name,t.description_raw) AS name,-{TRANSACTION_SPENT} AS amount_minor,t.origin,t.review_status,t.review_source "
                          f"FROM transactions t LEFT JOIN merchants m ON m.id=t.merchant_id WHERE {COUNTABLE} AND {scope} "
                          f"AND {SPENT_OR_REFUND} ORDER BY t.posted_date,t.id", params)
        if account_id is None:
            rows += self.query(f"SELECT 'receipt' AS kind,r.id,r.purchase_date AS day,r.total_minor<0 AS refund,r.currency,coalesce(m.canonical_name,'UNKNOWN') AS name,"
                               f"-{RECEIPT_SPENT} AS amount_minor,NULL AS origin,r.review_status,r.review_source FROM receipts r "
                               f"LEFT JOIN merchants m ON m.id=r.merchant_id WHERE {STANDALONE_RECEIPT} AND r.purchase_date BETWEEN ? AND ? "
                               "ORDER BY r.purchase_date,r.id", (start, end))
        counted = []
        for row in rows:
            key = (row["currency"], " ".join(normalize_name(row["name"]).split()[:3]) or "UNKNOWN")
            merchants[key][0] -= row["amount_minor"]
            merchants[key][1] += 1
            if recorder.live and key == only:
                counted.append(row)
        if counted:
            currency = only[0]
            charges, receipts = ([row for row in counted if row["kind"] == kind] for kind in ("transaction", "receipt"))
            recorder.add("Card and bank charges, less refunds", -sum(row["amount_minor"] for row in charges), currency, count=len(charges))
            if account_id is None:
                recorder.add("Receipts no card or bank line has replaced (returns negative)", -sum(row["amount_minor"] for row in receipts), currency, count=len(receipts))
            for row in counted:
                what = ("Refund · " if row["refund"] else "") if row["kind"] == "transaction" else "Return receipt · " if row["refund"] else "Receipt · "
                recorder.input(f"{row['kind']}:{row['id']}", f"{what}{row['name']} · {row['day']}", -row["amount_minor"], currency,
                               light(row["kind"], row["id"], row["origin"]), verification_of(row))
        return {key: tuple(value) for key, value in merchants.items()}

    def get_spending_by_category(self, value):
        categories = sorted(self._category_totals(value.start, value.end, value.account_id).items(), key=lambda item: (item[0][0], -item[1][0]))
        top = sorted(self._merchant_totals(value.start, value.end, value.account_id).items(), key=lambda item: -item[1][0])[:20]
        return {"period": {"start": value.start, "end": value.end},
                "categories": [{"currency": currency, "category": category, "transactions": count,
                                "spending": figure(total, currency, category_ref(value.start, value.end, currency, category, value.account_id))}
                               for (currency, category), (total, count) in categories],
                "top_merchants": [{"currency": currency, "merchant": name, "transactions": count,
                                   "spending": figure(total, currency, ref("spending.merchant", start=value.start, end=value.end, currency=currency,
                                                                           merchant=name, account_id=value.account_id))}
                                  for (currency, name), (total, count) in top]}

    def get_spending_items(self, value):
        """Counted money one item per row, like a statement that lists what was bought: each charge's, receipt's or bill's
        items with their share of what was paid, or the charge itself when no itemised receipt is matched to it; and money
        in, each deposit or pay stub net pay a row (kind income). status: reconciled (a statement line and a receipt or pay
        stub agree), statement (a line with neither), receipt or bill (one no line has replaced yet) or paystub."""
        dated, params = [], []
        for bound, operator in ((value.start, ">="), (value.end, "<=")):
            if bound is not None:
                dated.append(operator)
                params.append(bound)
        charge_scope = "".join(f" AND t.posted_date{operator}?" for operator in dated)
        receipt_scope = "".join(f" AND r.purchase_date{operator}?" for operator in dated)
        if value.account_id is not None:
            charge_scope += " AND t.account_id=?"
        linked = "(SELECT l.receipt_id FROM transaction_receipt_links l WHERE l.transaction_id=t.id AND l.review_status<>'rejected' ORDER BY l.id LIMIT 1)"
        paid = "(SELECT k.income_record_id FROM transaction_income_links k WHERE k.transaction_id=t.id AND k.review_status<>'rejected' ORDER BY k.id LIMIT 1)"
        account = [value.account_id] if value.account_id is not None else []
        rows = (f"SELECT 'transaction' AS source,t.id AS transaction_id,{linked} AS receipt_id,t.posted_date AS date,"
                f"coalesce(m.canonical_name,t.description_raw) AS merchant,t.description_raw AS description,{ROW_KIND} AS kind,i.position,i.description AS item,"
                f"i.line_total_minor,i.discount_minor,i.category_source AS item_category_source,{SPLIT_CATEGORY} AS category,{SPLIT_SPENT} AS amount_minor,"
                f"t.currency,a.display_name AS account,t.category_source,CASE WHEN {linked} IS NOT NULL THEN 'reconciled' ELSE 'statement' END AS status,"
                f"(SELECT document_id FROM receipts WHERE id={linked}) AS receipt_document_id,-{SPLIT_SPENT} AS signed_minor,NULL AS income_record_id "
                f"FROM transactions t JOIN accounts a ON a.id=t.account_id LEFT JOIN merchants m ON m.id=t.merchant_id {TRANSACTION_SPLITS} "
                f"LEFT JOIN receipt_items i ON i.id=s.receipt_item_id WHERE {COUNTABLE} AND {SPENT_OR_REFUND}{charge_scope}"
                # Money in: deposits and other credits, a deposit matched to its pay stub reconciled (docs/money.md "Money in and paystubs").
                # Interest earned is money in here too (EARNED_INTEREST); interest charged is a charge above.
                f" UNION ALL SELECT 'transaction',t.id,NULL,t.posted_date,coalesce(m.canonical_name,t.description_raw),t.description_raw,'income',NULL,NULL,"
                f"NULL,NULL,NULL,NULL,t.amount_minor,t.currency,a.display_name,t.category_source,CASE WHEN {paid} IS NOT NULL THEN 'reconciled' ELSE 'statement' END,"
                f"(SELECT document_id FROM income_records WHERE id={paid}),t.amount_minor,{paid} "
                f"FROM transactions t JOIN accounts a ON a.id=t.account_id LEFT JOIN merchants m ON m.id=t.merchant_id WHERE {COUNTABLE} AND {INFLOW} "
                f"AND NOT {SPENT_OR_REFUND}{charge_scope}")
        params = [*params, *account, *params[:len(dated)], *account]
        if value.account_id is None:
            rows += (f" UNION ALL SELECT 'receipt',NULL,r.id,r.purchase_date,coalesce(m.canonical_name,'Unknown merchant'),r.description,{ROW_KIND},i.position,i.description,"
                     f"i.line_total_minor,i.discount_minor,i.category_source,{RECEIPT_SPLIT_CATEGORY},{RECEIPT_SPLIT_SPENT},r.currency,NULL,NULL,"
                     f"CASE r.document_kind WHEN 'bill' THEN 'bill' ELSE 'receipt' END,r.document_id,-{RECEIPT_SPLIT_SPENT},NULL "
                     f"FROM receipts r LEFT JOIN merchants m ON m.id=r.merchant_id {RECEIPT_SPLITS} LEFT JOIN receipt_items i ON i.id=s.receipt_item_id "
                     f"WHERE {STANDALONE_RECEIPT}{receipt_scope}"
                     # Net pay from pay stubs no deposit has replaced yet.
                     " UNION ALL SELECT 'paystub',NULL,NULL,i.pay_date,coalesce(m.canonical_name,'Pay stub'),'Net pay','income',NULL,NULL,NULL,NULL,NULL,NULL,"
                     f"{STANDALONE_INCOME_MINOR},i.currency,NULL,NULL,'paystub',i.document_id,{STANDALONE_INCOME_MINOR},i.id FROM income_records i "
                     f"LEFT JOIN merchants m ON m.id=i.payer_merchant_id WHERE {STANDALONE_INCOME}{receipt_scope.replace('r.purchase_date', 'i.pay_date')}")
            params += params[:len(dated)] * 2
        clauses, filters = [], []
        if value.direction != "all":
            clauses.append("signed_minor<0" if value.direction == "out" else "signed_minor>0")
        if value.category:
            clauses.append("category=?")
            filters.append(" ".join(value.category.split()).lower())
        if value.categories:
            clauses.append(f"category IN ({','.join('?' * len(value.categories))})")
            filters += value.categories
        if value.currency:
            clauses.append("currency=?")
            filters.append(currency_code(value.currency))
        for token in normalize_name(value.query).split() if value.query else []:
            clauses.append("instr(' '||normalized_name(merchant||' '||coalesce(description,'')||' '||coalesce(item,''))||' ',?)>0")
            filters.append(f" {token} ")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connection() as db:
            total = db.execute(f"SELECT count(*) FROM ({rows}){where}", [*params, *filters]).fetchone()[0]
            found = [dict(row) for row in db.execute(
                f"SELECT * FROM ({rows}){where} ORDER BY date DESC,source,transaction_id DESC,receipt_id DESC,position IS NULL,position "
                "LIMIT ? OFFSET ?", [*params, *filters, value.limit, value.offset])]
            sums = db.execute(f"SELECT currency,sum(CASE WHEN signed_minor>0 THEN signed_minor ELSE 0 END),sum(CASE WHEN signed_minor<0 THEN -signed_minor ELSE 0 END) "
                              f"FROM ({rows}){where} GROUP BY currency ORDER BY currency", [*params, *filters]).fetchall()
        for row in found:
            row["amount"] = money(row["amount_minor"], row["currency"])
            row["line_total"] = money(row["line_total_minor"], row["currency"]) if row["line_total_minor"] is not None else None
            row["direction"] = "in" if row["signed_minor"] > 0 else "out"
        return {"items": found, "total_matching": total, "offset": value.offset, "limit": value.limit,
                "totals": [{"currency": currency, "in": money(money_in, currency), "out": money(money_out, currency), "net": money(money_in - money_out, currency)}
                           for currency, money_in, money_out in sums],
                "notes": ["amount is the item's share of what was paid, including its part of tax and receipt-wide discounts; "
                          "rows for one charge or receipt add up to it exactly. A refund or a returned item is negative.",
                          "kind: item (one receipt item), extra (a tip or an amount no item carries), charge (a whole charge or receipt without "
                          "items) or income (money in: a deposit, or a pay stub's net pay that no deposit has replaced yet; amount is positive).",
                          "signed_minor is negative for money out and positive for money in; direction filters on it, and totals add it up.",
                          RECEIPT_NOTE]}

    def compare_periods(self, value):
        first, second = (self._net_by_currency(period.start, period.end, period.account_id) for period in (value.first, value.second))
        comparisons = []
        for currency in sorted(set(first) | set(second)):
            before, after = first.get(currency, 0), second.get(currency, 0)
            comparisons.append({"currency": currency, "first": money(before, currency), "second": money(after, currency),
                                "change": figure(after - before, currency, change_ref("spending.net_change", value, currency)),
                                "percent_change": percent_change(before, after)})
        usd = None
        if not (set(first) | set(second)) <= {REPORTING}:
            totals = [self._usd_total(period.start, period.end, period.account_id, net, always=True)
                      for period, net in ((value.first, first), (value.second, second))]
            before, after = (total["net"]["minor"] for total in totals)
            usd = {"first": totals[0], "second": totals[1], "change": money(after - before, REPORTING), "percent_change": percent_change(before, after),
                   "status": "complete" if all(total["status"] == "complete" for total in totals) else "partial"}
        return {"first": value.first.model_dump(), "second": value.second.model_dump(), "by_currency": comparisons, "usd_total": usd,
                "notes": ["percent_change is null when the first period has no spending.", USD_NOTE]}

    def compare_categories(self, value):
        """Per-category spending in two periods, with the exact change between them."""
        first, second = (self._category_totals(period.start, period.end, period.account_id) for period in (value.first, value.second))
        rows = []
        for currency, category in sorted(set(first) | set(second), key=lambda key: (key[0], -second.get(key, (0, 0))[0], key[1])):
            before, after = first.get((currency, category), (0, 0))[0], second.get((currency, category), (0, 0))[0]
            rows.append({"currency": currency, "category": category, "first": money(before, currency), "second": money(after, currency),
                         "change": figure(after - before, currency, change_ref("spending.change", value, currency, category=category)),
                         "percent_change": percent_change(before, after)})
        return {"first": value.first.model_dump(), "second": value.second.model_dump(), "categories": rows,
                "notes": ["percent_change is null when the category had no spending in the first period."]}

    def _bill_parts(self, bill):
        """A confirmed recurring bill's projected amount by category: [(category, minor, receipt id that split it or None)].
        One proposed from a rent bill is split by its latest verified rent bill's lines (specs/bill-kinds FR-45a): the lines
        in utilities, up to the expected amount, go to utilities and the rest to the recurring bill's own category. Every
        other recurring bill, and a rent one with no verified rent bill left, projects whole to its one category."""
        expected = bill["expected_amount_minor"]
        whole = [(bill["category"] or "bills", expected, None)]
        if bill["source_receipt_id"] is None or not self.query(
                "SELECT 1 FROM receipts WHERE id=? AND document_kind='bill' AND bill_kind='rent'", (bill["source_receipt_id"],)):
            return whole
        latest = self.query("SELECT r.id,(SELECT COALESCE(SUM(i.line_total_minor),0) FROM receipt_items i WHERE i.receipt_id=r.id "
                            "AND i.review_status<>'rejected' AND i.category='utilities') AS utilities FROM receipts r "
                            "WHERE r.merchant_id=? AND r.currency=? AND r.document_kind='bill' AND r.bill_kind='rent' AND r.review_status='verified' "
                            "ORDER BY r.due_date DESC,r.id DESC LIMIT 1", (bill["merchant_id"], bill["currency"]))
        if not latest:
            return whole
        utilities = max(min(expected, latest[0]["utilities"]), 0)
        parts = [(bill["category"] or "housing", expected - utilities, latest[0]["id"]), ("utilities", utilities, latest[0]["id"])]
        return [part for part in parts if part[1]]

    def get_budgets(self, value, recorder=NULL, only=None):
        """Each monthly budget against the month's counted category spending, with the pace so far.
        Integer arithmetic only: 'ahead_of_pace' means spent/budget exceeds elapsed days/days in the month.
        only: (currency, category, "remaining" or "projected") whose steps a live recorder gets (finance/traces.py)."""
        index = month_index(value.month)
        start, end = month_label(index) + "-01", last_day(index)
        today = date.fromisoformat(iso(value.as_of)) if value.as_of else date.today()
        days = int(end[8:])
        elapsed = days if today.isoformat() > end else 0 if today.isoformat() < start else today.day
        spent = self._category_totals(start, end, None)
        # Confirmed recurring bills due this month and not yet paid in it: spending the category will still see.
        due = defaultdict(lambda: [0, [], []])
        for bill in self.query("SELECT o.*,m.canonical_name AS merchant FROM recurring_obligations o JOIN merchants m ON m.id=o.merchant_id "
                               "WHERE o.status='verified' AND o.next_due_date BETWEEN ? AND ? AND (o.last_paid_date IS NULL OR o.last_paid_date<?)",
                               (start, end, start)):
            for category, part, source in self._bill_parts(bill):
                key = (bill["currency"], category)
                due[key][0] += part
                due[key][1].append(bill["merchant"])
                due[key][2].append((bill, category, part, source))
        rows = []
        for budget in self.ledger.budgets():
            amount, currency = budget["amount_minor"], budget["currency"]
            used, count = spent.get((currency, budget["category"]), (0, 0))
            still_due, payees, bills = due.get((currency, budget["category"]), (0, [], []))
            shown = {"month": value.month, "currency": currency, "category": budget["category"]}
            if recorder.live and only and only[:2] == (currency, budget["category"]):
                spent_ref = category_ref(start, end, currency, budget["category"])
                if only[2] == "remaining":
                    recorder.step("Budget for the month", "+", amount, currency)
                    recorder.input(f"budget:{budget['id']}", f"Budget · {budget['category']}", amount, currency, light("budget", budget["id"], kind="manual"))
                    recorder.add("Spent so far", -used, currency, trace=spent_ref, count=count)
                else:
                    recorder.add("Spent so far", used, currency, trace=spent_ref, count=count)
                    for bill, category, part, source in bills:
                        expected = ref("bill.expected", obligation_id=bill["id"])
                        if source is None:
                            recorder.step(f"{bill['merchant']} · due {bill['next_due_date']}", "+", part, currency, trace=expected)
                        else:  # One part of a split bill: its own step, no drill-down (bill.expected is the whole amount).
                            recorder.step(f"{bill['merchant']} · due {bill['next_due_date']} · {category} part", "+", part, currency)
                        recorder.input(f"recurring:{bill['id']}", f"{bill['merchant']} · expected", bill["expected_amount_minor"], currency,
                                       light("recurring_obligation", bill["id"], kind="computed"), trace=expected)
                        if source is not None:
                            recorder.input(f"receipt:{source}", f"{bill['merchant']} · latest bill's {category} part", part, currency,
                                           light("receipt", source, kind="computed"))
            if used > amount:
                status = "over"
            elif elapsed == 0:
                status = "not_started"
            elif elapsed == days:
                status = "within"
            else:
                status = "ahead_of_pace" if used * days > amount * elapsed else "on_track"
            percent_used = (Decimal(used) * 100 / Decimal(amount)).quantize(Decimal("0.1"), ROUND_HALF_EVEN)
            # The meter's fill (0–100, capped), and over or left with its own positive amount, so the page does no math.
            rows.append({"id": budget["id"], "category": budget["category"], "currency": currency, "budget": money(amount, currency),
                         "spent": figure(used, currency, category_ref(start, end, currency, budget["category"])),
                         "remaining": figure(amount - used, currency, ref("budget.remaining", **shown)), "transactions": count,
                         "remaining_state": "over" if used > amount else "left", "over": money(max(used - amount, 0), currency),
                         "percent_used": str(percent_used), "meter_percent": str(min(max(percent_used, Decimal(0)), Decimal(100))), "status": status,
                         "recurring_due": money(still_due, currency), "recurring_payees": payees,
                         "projected": figure(used + still_due, currency, ref("budget.projected", **shown))})
        budgeted = {(row["currency"], row["category"]) for row in rows}
        unbudgeted = defaultdict(lambda: [0, 0])
        for (currency, category), (total, count) in spent.items():
            if (currency, category) not in budgeted:
                unbudgeted[currency][0] += total
                unbudgeted[currency][1] += count
        return {"month": value.month, "period": {"start": start, "end": end}, "days": days, "elapsed_days": elapsed, "budgets": rows,
                "unbudgeted": [{"currency": currency, "spent": money(total, currency), "transactions": count}
                               for currency, (total, count) in sorted(unbudgeted.items())],
                "notes": ["Spent is the month's counted spending in the category after refunds, the same figure as By category.",
                          "recurring_due is what confirmed recurring bills in the category still expect this month; projected is spent plus that.",
                          "Extracted transactions awaiting review are not counted until verified."]}

    def get_categories(self, _=None):
        """Every category in use by transactions, receipt items, budgets or rules, with its transaction count."""
        rows = self.query("SELECT category,sum(n) AS transactions FROM (SELECT t.category,count(*) AS n FROM transactions t WHERE t.category IS NOT NULL "
                          "GROUP BY 1 UNION ALL SELECT category,0 FROM category_splits WHERE category<>'uncategorized' UNION ALL SELECT category,0 FROM budgets "
                          "UNION ALL SELECT category,0 FROM category_rules) GROUP BY 1 ORDER BY 1")
        return {"categories": rows}

    def calculate_cashflow(self, value, recorder=NULL, only=None):
        """Money in (deposits, interest and other credits) less net spending, per currency. A live recorder gets each
        currency's two steps and every credit counted (finance/traces.py cashflow_net); only="inflow" leaves out the net
        spending step, for money in alone (cashflow_in)."""
        scope, params = scope_of(value.start, value.end, value.account_id)
        outflow = {currency: bucket["spending"] - bucket["refunds"] for (_, currency), bucket in self._totals(value.start, value.end, value.account_id).items()}
        credits = self.query(f"SELECT t.currency,sum(t.amount_minor) AS total,count(*) AS count FROM transactions t WHERE {COUNTABLE} AND {scope} "
                             f"AND {INFLOW} GROUP BY t.currency", params)
        inflow = {row["currency"]: row["total"] for row in credits}
        # Pay stubs no deposit has replaced yet count their net pay (docs/money.md "Money in and paystubs"); like receipts,
        # they have no account, so only household-wide figures include them.
        stubs = [] if value.account_id is not None else self.query(
            f"SELECT i.currency,sum({STANDALONE_INCOME_MINOR}) AS total,count(*) AS count FROM income_records i WHERE {STANDALONE_INCOME} "
            "AND i.pay_date BETWEEN ? AND ? GROUP BY i.currency", (value.start, value.end))
        for row in stubs:
            inflow[row["currency"]] = inflow.get(row["currency"], 0) + row["total"]
        excluded = self.query(f"SELECT count(*) AS count FROM transactions t WHERE {COUNTABLE} AND {scope} AND t.transaction_type IN ('transfer','payment')", params)[0]["count"]
        result = [{"currency": currency, "inflow": money(inflow.get(currency, 0), currency), "outflow": money(outflow.get(currency, 0), currency),
                   "net": money(inflow.get(currency, 0) - outflow.get(currency, 0), currency)} for currency in sorted(set(inflow) | set(outflow))]
        for row in result:
            shown = {"start": value.start, "end": value.end, "currency": row["currency"], "account_id": value.account_id}
            row["outflow"]["trace"], row["net"]["trace"] = ref("spending.net", **shown), ref("cashflow.net", **shown)
            row["inflow"]["trace"] = ref("cashflow.in", **shown)
        if recorder.live:
            counts = {row["currency"]: row["count"] for row in credits}
            paid = {row["currency"]: (row["total"], row["count"]) for row in stubs}
            for row in result:
                currency = row["currency"]
                pay, stub_count = paid.get(currency, (0, 0))
                recorder.step("Money in: deposits, interest and other credits", "+", inflow.get(currency, 0) - pay, currency, count=counts.get(currency, 0))
                if stub_count:
                    recorder.step("Pay stubs no deposit has replaced yet (net pay)", "+", pay, currency, count=stub_count)
                if only != "inflow":
                    recorder.add("Net spending", -outflow.get(currency, 0), currency, trace=row["outflow"]["trace"])
            for line in self.query(f"SELECT t.id,t.posted_date,coalesce(m.canonical_name,t.description_raw) AS name,t.currency,t.amount_minor,t.origin,"
                                   f"t.review_status,t.review_source FROM transactions t LEFT JOIN merchants m ON m.id=t.merchant_id "
                                   f"WHERE {COUNTABLE} AND {scope} AND {INFLOW} ORDER BY t.posted_date,t.id", params):
                recorder.input(f"transaction:{line['id']}", f"{line['name']} · {line['posted_date']}", line["amount_minor"], line["currency"],
                               light("transaction", line["id"], line["origin"]), verification_of(line))
            if value.account_id is None:
                for stub in self.query(f"SELECT i.id,i.pay_date,coalesce(m.canonical_name,'Pay stub') AS name,i.currency,{STANDALONE_INCOME_MINOR} AS net_pay_minor,i.review_status,"
                                       f"i.review_source FROM income_records i LEFT JOIN merchants m ON m.id=i.payer_merchant_id WHERE {STANDALONE_INCOME} "
                                       "AND i.pay_date BETWEEN ? AND ? ORDER BY i.pay_date,i.id", (value.start, value.end)):
                    recorder.input(f"income_record:{stub['id']}", f"Pay stub · {stub['name']} · {stub['pay_date']}", stub["net_pay_minor"], stub["currency"],
                                   light("income_record", stub["id"]), verification_of(stub))
        usd = None
        if not (set(inflow) | set(outflow)) <= {REPORTING}:
            spent = self._usd_total(value.start, value.end, value.account_id, outflow, always=True)
            foreign_pay = [] if value.account_id is not None else self.query(
                f"SELECT i.pay_date AS day,i.currency,{STANDALONE_INCOME_MINOR} AS amount_minor FROM income_records i WHERE {STANDALONE_INCOME} "
                "AND i.pay_date BETWEEN ? AND ? AND i.currency<>?", (value.start, value.end, REPORTING))
            received = self.rates.consolidate([("", REPORTING, inflow.get(REPORTING, 0)), *(
                (row["day"], row["currency"], row["amount_minor"]) for row in self.query(
                    f"SELECT coalesce(t.transaction_date,t.posted_date) AS day,t.currency,t.amount_minor FROM transactions t WHERE {COUNTABLE} AND {scope} "
                    f"AND {INFLOW} AND t.currency<>?", [*params, REPORTING]) + foreign_pay)])
            usd = {"inflow": received["usd"], "outflow": spent["net"], "net": money(received["usd"]["minor"] - spent["net"]["minor"], REPORTING),
                   "status": "complete" if received["status"] == spent["status"] == "complete" else "partial",
                   "rate_ids": sorted(set(received["rate_ids"]) | set(spent["rate_ids"])), "unresolved": received["unresolved"] + spent["unresolved"]}
        return {"period": {"start": value.start, "end": value.end}, "by_currency": result, "usd_total": usd,
                "excluded_transfers_and_card_payments": excluded, "coverage": self._coverage(scope, params, value.account_id)}

    # Obligations, bills, receipts and refunds -------------------------------------

    def get_recurring_obligations(self, value=None, recorder=NULL, only=None):
        """Recurring payments, proposed and confirmed, each a bill or a subscription (kind), with what the confirmed ones
        cost a month and a year. only: (currency, kind, "monthly" or "yearly") whose steps a live recorder gets: each
        payment's share rounded on its own, and the rounding of the exact sum as the rounding row."""
        kind = value.kind if value else None
        rows = self.query("SELECT r.*,m.canonical_name AS merchant FROM recurring_obligations r JOIN merchants m ON m.id=r.merchant_id "
                          "WHERE r.status IN ('proposed','verified') AND (? IS NULL OR r.kind=?) ORDER BY r.next_due_date", (kind, kind))
        monthly: dict[tuple[str, str], list] = defaultdict(lambda: [Decimal(0), 0])
        for row in rows:
            if row["status"] == "verified":
                total = monthly[(row["currency"], row["kind"])]
                total[0] += monthly_equivalent(row["expected_amount_minor"], row["frequency"])
                total[1] += 1
        totals = []
        for (currency, name), (month, count) in sorted(monthly.items()):
            month_minor = int(month.to_integral_value(ROUND_HALF_EVEN))
            year_minor = int((month * 12).to_integral_value(ROUND_HALF_EVEN))
            totals.append({"currency": currency, "kind": name, "count": count,
                           "monthly": figure(month_minor, currency, ref("recurring.total", currency=currency, kind=name, per="month")),
                           "yearly": figure(year_minor, currency, ref("recurring.total", currency=currency, kind=name, per="year"))})
            if recorder.live and only and only[:2] == (currency, name):
                yearly = only[2] == "year"
                self._record_recurring(rows, currency, name, recorder, 12 if yearly else 1, year_minor if yearly else month_minor)
        # expected_amount is a figure: its breakdown is the payments it averages (finance/traces.py bill_expected).
        includes = self._bill_includes({row["merchant_id"] for row in rows})
        return {"obligations": [{**row, "expected_amount": figure(row["expected_amount_minor"], row["currency"], ref("bill.expected", obligation_id=row["id"])),
                                 "includes": includes.get(row["merchant_id"], [])} for row in rows], "totals": totals,
                "notes": ["Proposed from a steady cadence of payments, one bill payment, a statement payee the local model read as a service, "
                          "or payment terms in a contract (source_document_id, evidence); each is a proposal until verified.",
                          "includes lists the subscription lines (such as Apple TV+) on the payee's latest bill; they're part of that bill, "
                          "not recurring payments of their own.",
                          "kind is the user's choice: a bill is a recurring payment they count as important, a subscription one they count as less so. "
                          "Both count in spending, budgets and the forecast.",
                          "totals are confirmed payments only: weekly ones count 52/12 times a month, others their amount over the months between payments."]}

    @staticmethod
    def _record_recurring(rows, currency, kind, recorder, months, total_minor):
        """Each confirmed payment's monthly (or yearly) cost, rounded on its own; the rounding row is the difference from
        rounding the exact sum once (core/categories.py monthly_equivalent)."""
        steps = 0
        for row in rows:
            if row["status"] == "verified" and (row["currency"], row["kind"]) == (currency, kind):
                part = int((monthly_equivalent(row["expected_amount_minor"], row["frequency"]) * months).to_integral_value(ROUND_HALF_EVEN))
                trace = ref("bill.expected", obligation_id=row["id"])
                recorder.step(f"{row['merchant']} · {row['frequency']}", "+", part, currency, trace=trace)
                recorder.input(f"recurring:{row['id']}", f"{row['merchant']} · expected each time", row["expected_amount_minor"], currency,
                               light("recurring_obligation", row["id"], kind="computed"), trace=trace)
                steps += part
        recorder.round(total_minor - steps, currency, note="Weekly payments count 52/12 times a month, others their amount over the months between "
                                                          "payments; the exact sum is rounded once, half to even.")

    def _bill_includes(self, merchant_ids):
        """{merchant id: [subscription line descriptions]} from each payee's latest bill (docs/money.md "Bills and their lines")."""
        found = {}
        for merchant_id in merchant_ids:
            latest = self.query("SELECT id FROM receipts WHERE document_kind='bill' AND merchant_id=? AND review_status<>'rejected' "
                                "ORDER BY purchase_date DESC,id DESC LIMIT 1", (merchant_id,))
            if latest:
                found[merchant_id] = [row["description"] for row in self.query(
                    "SELECT description FROM receipt_items WHERE receipt_id=? AND line_kind='subscription' AND review_status<>'rejected' ORDER BY position",
                    (latest[0]["id"],))]
        return found

    def get_upcoming_bills(self, value):
        """Confirmed recurring bills by next due date. Each matched payment moves a bill's next due date on,
        so a due date already past means no payment has been found since."""
        until, week = shift(value.as_of, value.days), shift(value.as_of, 7)
        bills = self.query("SELECT o.id,o.merchant_id,o.account_id,o.category,o.kind,o.frequency,o.currency,o.expected_amount_minor,o.last_paid_date,"
                           "o.next_due_date AS due_date,m.canonical_name AS provider FROM recurring_obligations o JOIN merchants m ON m.id=o.merchant_id "
                           "WHERE o.status='verified' AND o.next_due_date IS NOT NULL AND o.next_due_date<=? ORDER BY o.next_due_date,m.canonical_name", (until,))
        includes = self._bill_includes({bill["merchant_id"] for bill in bills})
        return {"as_of": value.as_of, "until": until,
                "bills": [{**bill, "includes": includes.get(bill["merchant_id"], []),
                           "amount_due": figure(bill["expected_amount_minor"], bill["currency"], ref("bill.expected", obligation_id=bill["id"])),
                           "payment_state": "due" if bill["due_date"] >= value.as_of else "overdue",
                           "group": "overdue" if bill["due_date"] < value.as_of else "this_week" if bill["due_date"] <= week else "later"} for bill in bills],
                "notes": ["Confirmed recurring bills only; proposed ones wait in Review.",
                          "group: overdue (before as_of), this_week (as_of to seven days on) or later.",
                          "Overdue means no matching payment has been imported since the due date. The amount is the average of the last three payments."]}

    def find_receipt(self, value):
        clauses, params = ["r.review_status<>'rejected'"], []
        for clause, item in (("r.purchase_date>=?", value.start), ("r.purchase_date<=?", value.end)):
            if item:
                clauses.append(clause)
                params.append(item)
        if value.amount is not None:
            if not value.currency:
                raise ValueError("Give the currency with an amount; it is never assumed.")
            clauses.append("r.total_minor=? AND r.currency=?")
            params += [abs(to_minor(value.amount, value.currency)), currency_code(value.currency)]
        rows = self.query("SELECT r.*,m.canonical_name AS merchant,(SELECT l.transaction_id FROM transaction_receipt_links l WHERE l.receipt_id=r.id "
                          "AND l.review_status<>'rejected' LIMIT 1) AS transaction_id FROM receipts r LEFT JOIN merchants m ON m.id=r.merchant_id WHERE "
                          + " AND ".join(clauses) + " ORDER BY r.purchase_date DESC", params)
        if value.merchant:
            wanted = name_tokens(value.merchant)
            rows = [row for row in rows if row["merchant"] and wanted & name_tokens(row["merchant"])]
        return {"receipts": [{**public_receipt(row), "total": money(row["total_minor"], row["currency"]) if row["total_minor"] is not None else None,
                              "evidence": self.ledger.evidence("receipt", row["id"])} for row in rows[:100]]}

    def find_purchase(self, value):
        return self.get_transactions(value)

    def get_statement(self, value):
        return self.ledger.record("statement", value.record_id)

    def match_receipt_to_transaction(self, value):
        receipt = self.ledger.record("receipt", value.record_id)
        links = self.query("SELECT * FROM transaction_receipt_links WHERE receipt_id=?", (value.record_id,))
        candidates = []
        if receipt["total_minor"] is not None and receipt["purchase_date"]:
            candidates = self.query("SELECT t.* FROM transactions t WHERE t.review_status<>'rejected' AND t.currency=? AND t.amount_minor=? "
                                    "AND coalesce(t.transaction_date,t.posted_date) BETWEEN ? AND ?",
                                    (receipt["currency"], -receipt["total_minor"], receipt["purchase_date"], shift(receipt["purchase_date"], RECEIPT_POSTING_DAYS)))
        return {"receipt_id": value.record_id, "links": links,
                "candidates": [{**row, "amount": money(row["amount_minor"], row["currency"]),
                                "merchant_overlap": bool(receipt.get("merchant") and name_tokens(receipt["merchant"]) & name_tokens(row["description_raw"]))}
                               for row in candidates]}

    def get_refunds(self, _=None):
        credits = self.query("SELECT t.*,l.id AS link_id,l.from_transaction_id AS purchase_id,l.review_status AS link_status FROM transactions t "
                             "LEFT JOIN transaction_links l ON l.link_type='refund' AND l.to_transaction_id=t.id AND l.review_status<>'rejected' "
                             f"WHERE t.transaction_type='refund' AND {COUNTABLE} ORDER BY t.posted_date DESC")
        evidence = self.query("SELECT r.*,m.canonical_name AS merchant,(SELECT l.transaction_id FROM transaction_receipt_links l WHERE l.receipt_id=r.id "
                              "AND l.review_status<>'rejected' LIMIT 1) AS credit_transaction_id FROM receipts r LEFT JOIN merchants m ON m.id=r.merchant_id "
                              "WHERE r.total_minor<0 AND r.review_status<>'rejected'")
        return {"posted_credits": [{**row, "amount": money(row["amount_minor"], row["currency"])} for row in credits],
                "refund_evidence": [{**public_receipt(row), "amount": money(-row["total_minor"], row["currency"]),
                                     "settlement": "posted_credit_found" if row["credit_transaction_id"] else
                                     "counted_from_receipt" if row["review_status"] == "verified" and row["purchase_date"] else "evidence_only_not_settled"}
                                    for row in evidence],
                "notes": ["An approved return receipt counts as a refund on its own (counted_from_receipt) until a matching posted credit "
                          "replaces it (posted_credit_found); one awaiting review is not counted yet."]}

    def get_unmatched_receipts(self, value):
        """Receipts in the period that no card or bank transaction matches yet. Approved ones count as spending
        on their own (from_receipts) until a matching line replaces them."""
        with self.connection() as db:
            dated = db.execute(f"SELECT r.id,(SELECT i.id FROM reconciliation_issues i WHERE i.issue_type='ambiguous_receipt_match' AND i.record_type='receipt' "
                               f"AND i.record_id=r.id AND i.status='open') AS issue_id FROM receipts r WHERE {UNLINKED_RECEIPT} "
                               "AND r.purchase_date BETWEEN ? AND ? ORDER BY r.purchase_date DESC,r.id", (value.start, value.end)).fetchall()
            undated = [row[0] for row in db.execute(f"SELECT r.id FROM receipts r WHERE {UNLINKED_RECEIPT} AND r.purchase_date IS NULL ORDER BY r.id")]
            totals = db.execute(f"SELECT r.currency,sum(r.total_minor) AS total,count(*) AS count FROM receipts r WHERE {UNLINKED_RECEIPT} "
                                "AND r.purchase_date BETWEEN ? AND ? AND r.total_minor IS NOT NULL GROUP BY r.currency ORDER BY r.currency",
                                (value.start, value.end)).fetchall()
            summaries = self.ledger.summaries(db, "receipt", [row["id"] for row in dated] + undated)
        return {"period": {"start": value.start, "end": value.end},
                "receipts": [{**summaries[row["id"]], "issue_id": row["issue_id"],
                              "reason": "several_possible_charges" if row["issue_id"] else "no_matching_charge"} for row in dated],
                "undated": [summaries[receipt_id] for receipt_id in undated],
                "by_currency": [{"currency": row["currency"], "total": money(row["total"], row["currency"]), "receipts": row["count"]} for row in totals],
                "notes": ["Approved unmatched receipts count as spending on their own (a return, with a negative total, as a refund); "
                          "when a card or bank line matches one, the line counts instead.",
                          "Receipts without a purchase date cannot be placed in a period and are listed separately."]}

    # Document text ----------------------------------------------------------------

    def search_documents(self, value):
        """Passages of saved document text containing the words, best first (library/text_index.py). Text only, no figures computed."""
        return text_index.search(self.store, value.query, value.document_type, value.limit)

    def get_document_text(self, value):
        """Consecutive lines of one document's saved text, to read a clause around a search hit."""
        return text_index.document_lines(self.store, value.document_id, value.around_line, value.lines)

    # Review queue -------------------------------------------------------------------

    def get_inventory(self, value):
        """Household items from approved receipt lines: in stock unless closed ones are asked for."""
        lots = ItemLedger(self.store).inventory(value.query, value.include_closed, 100)
        return {"items": [{"lot_id": lot["id"], "product": lot["name"], "brand": lot["brand"], "size": lot["size_text"], "category": lot["category"],
                           "status": lot["status"], "bought_on": lot["bought_on"], "closed_on": lot["closed_on"], "units": lot["units"]} for lot in lots],
                "notes": ["Only items from receipt lines the user approved are listed."]}

    # Exchange rates (docs/money.md "Currency conversion"): cached ECB reference rates only; nothing here goes to the network.

    def lookup_exchange_rate(self, value):
        """The cached ECB reference rate for converting currency on date into USD, with the rate_id to convert with."""
        try:
            handle = self.rates.lookup(value.currency, value.date)
        except FxError as exc:
            return {"status": "unavailable", "code": exc.code, "reason": str(exc), "currency": value.currency.upper(), "date": value.date}
        if handle is None:
            return {"status": "not_needed", "currency": REPORTING, "date": value.date, "reason": "USD amounts need no conversion."}
        return {"status": "found", **handle.view(),
                "notes": ["A reference rate estimates USD value; it is not what a card charged. A matched card charge counts instead."]}

    def convert_document_amount(self, value):
        """A receipt's total in USD at exactly the given rate_id, which must be the rate for its currency and date."""
        with self.connection() as db:
            receipt = db.execute("SELECT id,currency,total_minor,purchase_date,review_status FROM receipts WHERE id=?", (value.receipt_id,)).fetchone()
            if receipt is None:
                raise ValueError("Receipt not found.")
            if receipt["total_minor"] is None or receipt["purchase_date"] is None:
                raise ValueError("This receipt has no total or purchase date to convert.")
            handle = self.rates.resolve(value.rate_id, db)
            if handle.currency != receipt["currency"]:
                raise ValueError(f"That rate is for {handle.currency}; this receipt is in {receipt['currency']}.")
            if self.rates.lookup(receipt["currency"], receipt["purchase_date"], db).rate_id != handle.rate_id:
                raise ValueError("That rate is not the one for this receipt's purchase date. Look it up with the receipt's date.")
            charge = db.execute("SELECT t.id,t.amount_minor,t.currency FROM transaction_receipt_links l JOIN transactions t ON t.id=l.transaction_id "
                                "WHERE l.receipt_id=? AND l.review_status<>'rejected' AND t.review_status<>'rejected' ORDER BY l.id LIMIT 1",
                                (receipt["id"],)).fetchone()
        return {"receipt_id": receipt["id"], "original": money(receipt["total_minor"], receipt["currency"]),
                "usd": money(handle.convert(receipt["total_minor"]), REPORTING), "basis": "reference_conversion", "rate": handle.view(),
                "provisional": receipt["review_status"] != "verified",
                "matched_charge": {"transaction_id": charge["id"], "amount": money(-charge["amount_minor"], charge["currency"])} if charge else None,
                "notes": ["provisional: the receipt is not approved yet, and converting it approves nothing.",
                          "When matched_charge is present, that charge is what counts as spent, not this estimate."]}

    def review_queue(self, _=None):
        """Everything awaiting a decision, each item carrying display summaries of the records involved."""
        with self.connection() as db:
            records = []
            for record_type, table, label in (("statement", "statements", "period_end"), ("receipt", "receipts", "purchase_date"),
                                              ("income_record", "income_records", "pay_date")):
                rows = db.execute(f"SELECT id,review_status,validation_json,{label} AS date,currency FROM {table} WHERE review_status IN ('proposed','needs_review') ORDER BY id").fetchall()
                summaries = self.ledger.summaries(db, record_type, [row["id"] for row in rows])
                records += [{"record_type": record_type, "id": row["id"], "review_status": row["review_status"], "date": row["date"],
                             "issues": json.loads(row["validation_json"]), "summary": summaries.get(row["id"])} for row in rows]
            links = [dict(row) for row in db.execute(
                "SELECT 'receipt' AS kind,l.id,l.match_score,l.match_method,l.transaction_id AS from_id,l.receipt_id AS to_id FROM transaction_receipt_links l "
                "WHERE l.review_status='proposed' UNION ALL SELECT l.link_type,l.id,l.match_score,l.match_method,l.from_transaction_id,l.to_transaction_id "
                "FROM transaction_links l WHERE l.review_status='proposed' UNION ALL SELECT 'income',l.id,l.match_score,l.match_method,l.transaction_id,"
                "l.income_record_id FROM transaction_income_links l WHERE l.review_status='proposed'")]
            issues = [{**dict(row), "detail": json.loads(row["detail_json"])} for row in db.execute("SELECT * FROM reconciliation_issues WHERE status='open' ORDER BY id")]
            # One batched lookup per record type for everything the links and issues mention.
            wanted = {"transaction": [link["from_id"] for link in links] + [link["to_id"] for link in links if link["kind"] not in ("receipt", "income")]
                      + [candidate for issue in issues for candidate in issue["detail"]["candidate_transaction_ids"]]
                      + [issue["record_id"] for issue in issues if issue["record_type"] == "transaction"],
                      "receipt": [link["to_id"] for link in links if link["kind"] == "receipt"]
                      + [issue["record_id"] for issue in issues if issue["record_type"] == "receipt"],
                      "income_record": [link["to_id"] for link in links if link["kind"] == "income"]
                      + [issue["record_id"] for issue in issues if issue["record_type"] == "income_record"]}
            summaries = {kind: self.ledger.summaries(db, kind, ids) for kind, ids in wanted.items()}
            # A contribution or purchase paid into an investment account, when several bank lines could have paid it.
            summaries["investment_event"] = {}
            for issue in issues:
                row = db.execute("SELECT e.id,e.event_date,e.amount_minor,e.document_id,a.name,a.currency FROM investment_events e "
                                 "JOIN investment_accounts a ON a.id=e.account_id WHERE e.id=?", (issue["record_id"],)).fetchone() \
                    if issue["record_type"] == "investment_event" else None
                if row:
                    summaries["investment_event"][row["id"]] = {"record_type": "investment_event", "name": f"Paid into {row['name']}", "date": row["event_date"],
                                                                "amount": money(row["amount_minor"], row["currency"]), "document_id": row["document_id"]}
        for link in links:
            link["match_signals"] = link["match_method"].split("+")
            link["from"] = summaries["transaction"].get(link["from_id"])
            link["to"] = summaries["receipt" if link["kind"] == "receipt" else "income_record" if link["kind"] == "income" else "transaction"].get(link["to_id"])
        for issue in issues:  # A family_correction question lists the family's changes in detail["corrections"].
            del issue["detail_json"]
            issue["record"] = summaries.get(issue["record_type"], {}).get(issue["record_id"])
            issue["candidates"] = [summaries["transaction"][candidate] for candidate in issue["detail"]["candidate_transaction_ids"] if candidate in summaries["transaction"]]
        return {"records": records, "links": links, "issues": issues}


# Typed registry: tool name -> (input model, method name). Tools only read the ledger.
TOOLS = {"get_accounts": (EmptyInput, "get_accounts"), "get_account_balance": (AccountInput, "get_account_balance"),
         "get_transactions": (TransactionsInput, "get_transactions"), "get_spending": (PeriodInput, "get_spending"),
         "spending_series": (SeriesInput, "spending_series"),
         "get_spending_by_category": (PeriodInput, "get_spending_by_category"), "get_spending_items": (SpendingItemsInput, "get_spending_items"),
         "compare_periods": (CompareInput, "compare_periods"),
         "compare_categories": (CompareInput, "compare_categories"),
         "calculate_cashflow": (PeriodInput, "calculate_cashflow"), "get_recurring_obligations": (RecurringInput, "get_recurring_obligations"),
         "get_upcoming_bills": (AsOfInput, "get_upcoming_bills"), "find_receipt": (ReceiptSearchInput, "find_receipt"),
         "get_unmatched_receipts": (PeriodInput, "get_unmatched_receipts"),
         "find_purchase": (TransactionsInput, "find_purchase"), "get_statement": (RecordInput, "get_statement"),
         "match_receipt_to_transaction": (RecordInput, "match_receipt_to_transaction"), "get_refunds": (EmptyInput, "get_refunds"),
         "review_queue": (EmptyInput, "review_queue"), "get_inventory": (InventoryInput, "get_inventory"),
         "get_tax_zen_status": (TaxYearInput, "get_tax_zen_status"),
         "get_budgets": (BudgetInput, "get_budgets"), "get_categories": (EmptyInput, "get_categories"),
         "search_documents": (DocumentSearchInput, "search_documents"), "get_document_text": (DocumentTextInput, "get_document_text"),
         "lookup_exchange_rate": (RateInput, "lookup_exchange_rate"), "convert_document_amount": (ConvertInput, "convert_document_amount"),
         **ITEM_TOOLS, **ANOMALY_TOOLS}
ToolName = Literal[*TOOLS]  # type: ignore[valid-type]
# Assistant routing (docs/household.md "Item analysis", docs/documents.md "Searching document text"): item questions see the item tools and
# spending basics; questions about what a document says see the document tools and a few ledger basics; every other
# question sees the finance tools. A smaller list keeps a small model's prompt short. search_documents is in every route
# as the fallback for anything the ledger does not hold.
DOCUMENT_TOOLS = frozenset({"search_documents", "get_document_text"})
ITEM_ROUTE = frozenset({*ITEM_TOOLS, "get_inventory", "get_spending", "get_spending_by_category", "get_transactions", "find_receipt", "search_documents"})
DOCUMENT_ROUTE = frozenset({*DOCUMENT_TOOLS, "get_accounts", "get_recurring_obligations", "get_upcoming_bills", "find_receipt"})
FINANCE_ROUTE = frozenset(name for name in TOOLS if name not in ITEM_TOOLS and name != "get_document_text")


def call_tool(tools, name, arguments):
    model, method = TOOLS[name]
    return getattr(tools, method)(model.model_validate(arguments or {}))
