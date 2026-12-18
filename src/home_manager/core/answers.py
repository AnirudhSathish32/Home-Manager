"""Checked answers for one donated document (docs/evals.md).

The shape a donor's check is saved in (library/donations.py) and the eval suite grades against (evals/). Keys are the
normalized record's keys (documents/extraction.normalize), so a model's result and its answers compare field by field.
Each critical field is correct (the proposal was right), fixed (the person typed the right value) or unchecked (no one
looked; never scored). Rows count only when someone confirmed the list complete. Amounts are integer minor units.
"""

from datetime import date
from decimal import Decimal
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from .money import EXPONENTS

ANSWERS_FORMAT = "home-manager-answers/2"
# /2 added a receipt's kind (receipt_kind). A /1 file is read as /2 with the kind not checked (Answers.upgrade).
TAX_FORMAT = "home-manager-answers/3"
FORMATS = ("home-manager-answers/1", ANSWERS_FORMAT, TAX_FORMAT)
# investment_statement is for the eval suite's synthetic cases only (docs/evals.md "The two table readers"): a donation offers no investment statement
# (documents/donations.py RECORD_DOCUMENT_TYPES), so no donated answers file holds one.
DOCUMENT_TYPES = ("receipt", "bank_statement", "credit_card_statement", "paystub", "bill", "investment_statement")
STATES = ("correct", "fixed", "unchecked")
PAY_GROUPS = ("earnings", "pre_tax", "tax", "post_tax", "employer_paid")
# The kinds a receipt is read as (documents/extraction.py RECEIPT_KINDS; docs/documents.md "Receipt kinds"): which form the reading used.
RECEIPT_KINDS = ("fuel", "dining", "grocery", "general")
# Fields whose value is one of a fixed list.
CHOICES = {"receipt_kind": RECEIPT_KINDS}
# The fields a person checks for each document type, in the order they are shown.
CRITICAL = {
    "receipt": ("receipt_kind", "merchant", "purchase_date", "currency", "subtotal_minor", "tax_minor", "tip_minor", "total_minor"),
    "bank_statement": ("institution", "period_start", "period_end", "currency", "opening_balance_minor", "closing_balance_minor"),
    "credit_card_statement": ("institution", "period_start", "period_end", "due_date", "currency", "previous_balance_minor",
                              "statement_balance_minor", "minimum_payment_minor"),
    "paystub": ("payer_or_employer", "pay_date", "period_start", "period_end", "currency", "gross_pay_minor", "net_pay_minor",
                "taxes_minor", "deductions_minor", "gross_pay_ytd_minor", "net_pay_ytd_minor"),
    # total_minor is the bill's new charges, what counts; amount_due_minor includes any past-due balance.
    "bill": ("provider", "issue_date", "due_date", "currency", "amount_due_minor", "total_minor"),
    "investment_statement": ("institution", "period_end", "currency", "ending_value_minor"),
}
# The record's row list and the columns checked in each row.
ROWS = {
    "receipt": ("items", ("description", "line_total_minor")),
    "bank_statement": ("transactions", ("posted_date", "description", "amount_minor")),
    "credit_card_statement": ("transactions", ("posted_date", "description", "amount_minor")),
    "paystub": ("lines", ("description", "line_group", "current_minor", "ytd_minor")),
    "bill": ("items", ("description", "line_total_minor", "line_holder")),
    # The normalized record's own names: a holding's description is its `name` (evals/graders.py ROW_ALIASES).
    "investment_statement": ("holdings", ("description", "quantity", "value_minor")),
}
LABELS = {"receipt_kind": "Receipt kind", "merchant": "Merchant", "purchase_date": "Purchase date", "currency": "Currency", "subtotal_minor": "Subtotal", "tax_minor": "Tax",
          "tip_minor": "Tip", "total_minor": "Total", "institution": "Bank or card issuer", "period_start": "Period start",
          "period_end": "Period end", "due_date": "Due date", "opening_balance_minor": "Opening balance", "closing_balance_minor": "Closing balance",
          "previous_balance_minor": "Previous balance", "statement_balance_minor": "Statement balance", "minimum_payment_minor": "Minimum payment",
          "payer_or_employer": "Employer", "pay_date": "Pay date", "gross_pay_minor": "Gross pay", "net_pay_minor": "Net pay",
          "taxes_minor": "Taxes", "deductions_minor": "Deductions", "gross_pay_ytd_minor": "Gross pay, year to date",
          "net_pay_ytd_minor": "Net pay, year to date", "description": "Description", "line_total_minor": "Amount", "posted_date": "Date",
          "amount_minor": "Amount", "line_group": "Group", "current_minor": "This period", "ytd_minor": "Year to date",
          "provider": "Provider", "issue_date": "Issue date", "amount_due_minor": "Amount due", "line_holder": "For",
          "ending_value_minor": "Ending value", "quantity": "Quantity", "value_minor": "Value"}
DATES = {"purchase_date", "period_start", "period_end", "due_date", "pay_date", "posted_date", "issue_date"}
MAX_ROWS = 500
MAX_MINOR = 10**15
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def kind_of(name):
    """money, date, currency, group, choice or text: how a field's value is written and compared."""
    if name in CHOICES:
        return "choice"
    if name.endswith("_minor"):
        return "money"
    if name in DATES:
        return "date"
    return {"currency": "currency", "line_group": "group"}.get(name, "text")


def check_value(name, value):
    """The value if it is valid for its field, else ValueError. None means the document does not print it."""
    if value is None:
        return None
    kind = kind_of(name)
    if kind == "money":
        if isinstance(value, bool) or not isinstance(value, int) or abs(value) > MAX_MINOR:
            raise ValueError(f"{LABELS.get(name, name)} must be a whole number of minor units.")
        return value
    if not isinstance(value, str) or CONTROL.search(value):
        raise ValueError(f"{LABELS.get(name, name)} must be plain text.")
    if kind == "date":
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError
            date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{LABELS.get(name, name)} must be a date written YYYY-MM-DD.") from None
        return value
    if kind == "currency":
        if value not in EXPONENTS:
            raise ValueError("Currency must be a supported three-letter code such as USD.")
        return value
    if kind == "group":
        if value not in PAY_GROUPS:
            raise ValueError("A pay line's group must be one of: " + ", ".join(PAY_GROUPS) + ".")
        return value
    if kind == "choice":
        if value not in CHOICES[name]:
            raise ValueError(f"{LABELS.get(name, name)} must be one of: " + ", ".join(CHOICES[name]) + ".")
        return value
    value = " ".join(value.split())
    if not value or len(value) > 200:
        raise ValueError(f"{LABELS.get(name, name)} must be 1 to 200 characters.")
    return value


class FieldAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int | str | None = None
    state: Literal["correct", "fixed", "unchecked"] = "unchecked"


def tax_code(value, limit):
    # Same whole-code identity as finance.splits.printed_code.
    code = "".join(value.split()).upper()
    if CONTROL.search(value) or not 1 <= len(code) <= limit:
        raise ValueError("Invalid tax code.")
    return code


def tax_rate(value):
    rate = value.removesuffix("%").strip()
    if CONTROL.search(value) or not re.fullmatch(r"[+]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)", rate) or Decimal(rate) > 100:
        raise ValueError("Invalid tax rate.")
    return value


Mark = Annotated[str, AfterValidator(lambda value: tax_code(value, 10))]
Label = Annotated[str, AfterValidator(lambda value: tax_code(value, 20))]
Rate = Annotated[str, AfterValidator(tax_rate)]
Minor = Annotated[int, Field(ge=0, le=MAX_MINOR)]
Index = Annotated[int, Field(ge=0, lt=MAX_ROWS)]


class TaxModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TaxValue[T](TaxModel):
    value: T
    state: Literal["correct", "fixed", "unchecked"]


class TaxMark(TaxValue[Mark | None]):
    row: Index


class TaxLine(TaxModel):
    code: TaxValue[Label]
    rate_text: TaxValue[Rate | None]
    taxable_minor: TaxValue[Minor | None]
    amount_minor: TaxValue[Minor | None]


class TaxCoverage(TaxModel):
    mark: Mark
    lines: list[Index] = Field(max_length=MAX_ROWS)

    @field_validator("lines")
    @classmethod
    def distinct_targets(cls, lines):
        if len(set(lines)) != len(lines):
            raise ValueError("Repeated tax line target.")
        return lines


class TaxAnswers(TaxModel):
    marks: list[TaxMark] = Field(max_length=MAX_ROWS)
    lines: list[TaxLine] = Field(max_length=MAX_ROWS)
    lines_complete: bool
    coverage: list[TaxCoverage] = Field(max_length=MAX_ROWS)

    @field_validator("marks")
    @classmethod
    def distinct_rows(cls, marks):
        if len({mark.row for mark in marks}) != len(marks):
            raise ValueError("Repeated tax mark row.")
        return marks

    @field_validator("coverage")
    @classmethod
    def valid_assignments(cls, coverage, info):
        marks = {mark.value for mark in info.data.get("marks", [])}
        count = len(info.data.get("lines", []))
        if len({entry.mark for entry in coverage}) != len(coverage):
            raise ValueError("Repeated coverage assignment.")
        for entry in coverage:
            if entry.mark not in marks or any(index >= count for index in entry.lines):
                raise ValueError("Unknown coverage mark or line.")
        return coverage


class Answers(BaseModel):
    """answers.json for one case. rows is None until someone looks at the row list."""
    model_config = ConfigDict(extra="forbid")
    format: Literal["home-manager-answers/2", "home-manager-answers/3"] = ANSWERS_FORMAT
    document_type: Literal["receipt", "bank_statement", "credit_card_statement", "paystub", "bill", "investment_statement"]
    fields: dict[str, FieldAnswer]
    rows: list[dict[str, int | str | None]] | None = Field(default=None, max_length=MAX_ROWS)
    rows_state: Literal["correct", "fixed", "unchecked"] = "unchecked"
    rows_complete: bool | None = None
    tax: TaxAnswers | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("tax", mode="before")
    @classmethod
    def receipt_only(cls, value, info):
        if value is None or info.data.get("document_type") != "receipt":
            raise ValueError("Tax answers require a /3 receipt.")
        return value

    @field_validator("tax")
    @classmethod
    def valid_rows(cls, tax, info):
        count = len(info.data.get("rows") or [])
        if any(mark.row >= count for mark in tax.marks):
            raise ValueError("Unknown tax mark row.")
        return tax

    @model_validator(mode="before")
    @classmethod
    def upgrade(cls, data):
        """A /1 answers file (before the receipt's kind was checked): the same answers with the kind not checked."""
        if isinstance(data, dict) and "tax" in data and data.get("format") != TAX_FORMAT:
            raise PydanticCustomError("tax_format", "Tax answers require explicit format /3.")
        if isinstance(data, dict) and data.get("format") == FORMATS[0]:
            data = {**data, "format": ANSWERS_FORMAT}
            if data.get("document_type") == "receipt" and isinstance(data.get("fields"), dict) and "receipt_kind" not in data["fields"]:
                data["fields"] = {"receipt_kind": {"value": None, "state": "unchecked"}, **data["fields"]}
        return data

    @model_validator(mode="after")
    def consistent(self):
        expected = CRITICAL[self.document_type]
        if set(self.fields) != set(expected):
            raise ValueError("Answers must list exactly the critical fields of a " + self.document_type.replace("_", " ") + ".")
        for name, answer in self.fields.items():
            answer.value = check_value(name, answer.value)
        _, columns = ROWS[self.document_type]
        for row in self.rows or []:
            if set(row) != set(columns):
                raise ValueError("Each row must have exactly these columns: " + ", ".join(columns) + ".")
            for name in columns:
                row[name] = check_value(name, row[name])
            if row["description"] is None:
                raise ValueError("Each row needs a description.")
        if self.rows_state == "unchecked":
            self.rows_complete = None
        elif self.rows is None:
            raise ValueError("Checked rows need the row list.")
        return self

    def has_checked_tax(self):
        tax = self.tax
        if tax is None:
            return False
        return (tax.lines_complete or bool(tax.coverage)
                or any(mark.state != "unchecked" for mark in tax.marks)
                or any(component.state != "unchecked" for line in tax.lines for _, component in line))

    def checked_fields(self):
        return {name: answer.value for name, answer in self.fields.items() if answer.state != "unchecked"}


def empty_answers(document_type, record):
    """Unchecked answers prefilled from a normalized record (the model's proposal, with any corrections applied)."""
    key, columns = ROWS[document_type]
    fields = {}
    for name in CRITICAL[document_type]:
        try:
            value = check_value(name, record.get(name))
        except ValueError:
            value = None
        fields[name] = FieldAnswer(value=value)
    source = record.get(key) or []
    if document_type == "receipt" and (len(source) > MAX_ROWS or len(record.get("tax_lines") or []) > MAX_ROWS):
        raise ValueError("Receipt items or tax lines exceed the answer limit.")
    rows = []
    for row in source[:MAX_ROWS]:
        clean = {}
        for name in columns:
            try:
                clean[name] = check_value(name, row.get(name))
            except ValueError:
                clean[name] = None
        clean["description"] = clean["description"] or "(no description)"
        rows.append(clean)
    return Answers(document_type=document_type, fields=fields, rows=rows)
