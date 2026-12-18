"""Answers built from a record's review (docs/evals.md "Donating documents").

Plain data in, plain data out, no database: the loader in documents/donations.py reads the record, its corrections and the
reading's saved header, and these functions decide each critical field's state. A value the person confirmed or typed is
graded (correct when it equals the model's proposal, fixed when it doesn't); a value only the app produced is never
graded, and a value the app worked out itself is not a value from the document or from the person (so never graded).
"""

from collections import Counter
from decimal import Decimal, InvalidOperation
import json

from ..core.answers import CRITICAL, MAX_ROWS, ROWS, TAX_FORMAT, Answers, check_value
from ..core.money import MoneyError, to_minor
from ..finance.ledger import ADDED_LINE, ADDED_TAX, TAX_FIELDS, UNDO_REASON, normalize_name, tax_ref
from ..finance.splits import printed_code

NOTHING_GRADED = "Nothing on this record is reviewed or corrected by you yet. Check it field by field instead."
NO_DESCRIPTION = "(no description)"
NAME_FIELDS = ("merchant", "provider", "payer_or_employer")
# Each critical field and the `record_corrections.field` a hand edit of it is kept under (finance/ledger.py CORRECTABLE).
# currency is not correctable, so it never has a standing correction and is never fixed from one.
CORRECTED_BY = {
    "receipt": {"receipt_kind": "receipt_kind", "merchant": "merchant", "purchase_date": "purchase_date", "subtotal_minor": "subtotal", "tax_minor": "tax", "tip_minor": "tip",
                "total_minor": "total"},
    "bill": {"provider": "merchant", "issue_date": "issue_date", "due_date": "due_date", "amount_due_minor": "amount_due", "total_minor": "total"},
    "paystub": {"payer_or_employer": "payer", "pay_date": "pay_date", "period_start": "period_start", "period_end": "period_end",
                "gross_pay_minor": "gross_pay", "net_pay_minor": "net_pay", "taxes_minor": "taxes", "deductions_minor": "deductions",
                "gross_pay_ytd_minor": "gross_pay_ytd", "net_pay_ytd_minor": "net_pay_ytd"},
}
# The plain flags the loader reads, and the critical field each one makes "worked out by the app" (plan P2).
WORKED_OUT_FLAGS = {"receipt": {"tip_worked_out": "tip_minor", "subtotal_unprinted": "subtotal_minor"},
                    "bill": {"new_charges_unprinted": "total_minor", "amount_due_worked_out": "amount_due_minor"},
                    "paystub": {"taxes_worked_out": "taxes_minor", "deductions_worked_out": "deductions_minor"}}


def standing(corrections):
    """Whether the person's correction of one field stands: its latest correction (oldest first in `corrections`, each with value, previous and reason)
    exists and isn't an undo back to what the first correction replaced. The rule Ledger.worked_out_tip and unit_price_correction_applies use."""
    if not corrections:
        return False
    first, last = corrections[0], corrections[-1]
    return not (last["reason"] == UNDO_REASON and last["value"] == first["previous"])


def standing_fields(kind, corrections):
    """{critical field: whether a correction of it stands} for the fields a person can correct; corrections: {correction field: [rows, oldest first]}."""
    return {field: standing(corrections.get(name) or []) for field, name in CORRECTED_BY[kind].items()}


def printed(header, names, stored, currency):
    """Whether the reading's saved header printed this value: one of the header fields `names` is proposed and converts to exactly `stored`, compared as
    magnitudes (a return's amounts are signed). No header, a missing field, a failed conversion or another amount means it isn't printed."""
    for name in names:
        field = (header or {}).get(name) or {}
        if field.get("status") != "proposed" or not isinstance(field.get("value"), str):
            continue
        try:
            if abs(to_minor(field["value"], currency)) == abs(stored):
                return True
        except (MoneyError, ValueError):
            continue
    return False


def cited(header, name):
    """The line ids a header field cites."""
    return {cite.get("line_id") for cite in ((header or {}).get(name) or {}).get("evidence") or []}


def amount_due_worked_out(header, details, stored, currency):
    """A bill's amount due the app worked out or substituted (plan P2): the reading's own flag, a value the header doesn't print (an invoice's remaining
    balance is its balance due), or a header amount due that cites only lines the new charges cite (the bill engine's one-piece FR-142 b)."""
    if (details or {}).get("amount_due_worked_out"):
        return True
    if stored is None:
        return False
    if not printed(header, ("amount_due", "balance_due"), stored, currency):
        return True
    due, new = cited(header, "amount_due"), cited(header, "new_charges")
    return bool(due) and due <= new


def worked_out_fields(kind, flags, standing_by_field):
    """The critical fields the app worked out for this record, in the order they're shown: the flags the loader set for this kind, less any field the
    person's own correction stands on (it comes from the person then, and Undo back to the first value makes it worked out again)."""
    fields = {WORKED_OUT_FLAGS.get(kind, {})[flag] for flag, on in flags.items() if on and flag in WORKED_OUT_FLAGS.get(kind, {})}
    return [name for name in CRITICAL[kind] if name in fields and not standing_by_field.get(name)]


def clean(name, value):
    try:
        return check_value(name, value)
    except ValueError:
        return None


def current_fields(kind, proposal, columns, names, texts, worked_out):
    """{critical field: the record's current value} for each field that has one. proposal: the donation's projected fields; columns: the record's
    column values by critical field name; names: the record's merchant or employer name by name field; texts: a standing correction's text for a name
    field. A worked-out field has none. A name field's value is the correction's text when one stands, else the proposal's own text when the record's
    name is the same identity as it (normalize_name), else none: the ledger's canonical name may be another receipt's spelling (never guessed)."""
    found = {}
    for name in CRITICAL[kind]:
        if name in worked_out:
            continue
        if name in NAME_FIELDS:
            if name in texts:
                found[name] = clean(name, texts[name])
            elif normalize_name(names.get(name)) == normalize_name(proposal.get(name)):
                found[name] = proposal.get(name)
        elif name in columns:
            found[name] = clean(name, columns[name])
    return found


def row_tuples(kind, rows):
    """Rows cleaned as Donations.project cleans a proposal's, a missing description made "(no description)", as column tuples."""
    _, columns = ROWS[kind]
    cleaned = []
    for row in rows:
        values = {name: clean(name, row.get(name)) for name in columns}
        values["description"] = values["description"] or NO_DESCRIPTION
        cleaned.append(values)
    return cleaned


def supplied(chain, column):
    """Added rows store whole snapshots. Follow changed components, including clears and Undo."""
    checked = previous = False
    for change in chain:
        # Undo always reverses the latest version, even when that version was itself an Undo.
        if change["reason"] == UNDO_REASON:
            checked, previous = previous, checked
            continue
        previous = checked
        before, after = (json.loads(change[key] or "{}") for key in ("previous", "value"))
        if before.get(column) != after.get(column):
            checked = True
    return checked


def receipt_tax(items, lines, reading, confirmed, changes, item_state, tax_state):
    """Project live occurrences only. Ledger holds and restores refer to the latest chain row."""
    def active(field):
        chain = changes.get(field)
        if not chain or chain[-1]["id"] in tax_state["held"]:
            return None
        latest = chain[-1]["id"]
        key = tax_state["restore"].get(str(latest), latest)
        return next((change for change in chain if change["id"] == key), None)

    def component(value, original, edited, column=None):
        state = "fixed" if edited else "unchecked"
        if confirmed:
            equal = value == original
            if isinstance(original, str) and isinstance(value, str):
                if column == "rate_text":
                    try:
                        equal = Decimal(value.removesuffix("%")) == Decimal(original.removesuffix("%"))
                    except InvalidOperation:
                        raise ValueError("Invalid tax rate.") from None
                elif column == "code":
                    equal = printed_code(value) == printed_code(original)
            state = "correct" if equal else "fixed"
        return {"value": value, "state": state}

    choice = active("tax_coverage")
    targets = {}
    if choice:
        saved = json.loads(choice["value"])
        targets = {mark: [] for mark in saved["_none"]}
        if saved.keys() - {"_none"} - {tax_ref(line) for line in lines}:
            raise ValueError("Invalid tax coverage target.")
        for index, line in enumerate(lines):
            marks = saved.get(tax_ref(line), [])
            if (json.loads(line["covers_json"] or "null") != {"marks": marks, "none": saved["_none"]}
                    or set(marks).intersection(saved["_none"])):
                raise ValueError("Inconsistent tax coverage.")
            for mark in marks:
                targets.setdefault(mark, []).append(index)

    marks, coverage = [], []
    source = reading.get("items") or []
    excluded = set(item_state["held"] + item_state["undone"])
    for i, item in enumerate(items):
        position, key = item["position"], item["added_key"]
        value = printed_code(item["tax_code"]) or None
        original = object()  # An addition has no reading, even for a blank.
        if key:
            edited = supplied(changes.get(ADDED_LINE + key, []), "tax_code")
        else:
            if 1 <= position <= len(source):
                original = printed_code(source[position - 1].get("tax_code")) or None
            chain = changes.get(f"tax_code:{position}")
            edited = standing(chain) and str(chain[-1]["id"]) not in excluded
        if confirmed or edited or value in targets:
            marks.append({"row": i, **component(value, original, edited)})
        if value in targets and not any(entry["mark"] == value for entry in coverage):
            coverage.append({"mark": value, "lines": targets[value]})

    projected = []
    for line in lines:
        baseline = json.loads(line["read_json"] or "{}")
        entry = {}
        for name, (column, _) in TAX_FIELDS.items():
            if line["added_key"]:
                edited = supplied(changes.get(ADDED_TAX + line["added_key"], []), column)
            else:
                edited = active(f"tax_line:{line['read_key']}:{name}")
            entry[column] = component(line[column], baseline.get(column, object()), edited, column)
        projected.append(entry)
    if not confirmed and not coverage and not any(c["state"] == "fixed" for line in projected for c in line.values()):
        if not marks:
            return None
        projected = []  # A lone mark correction needs no tax line context.
    if len(items) > MAX_ROWS or len(lines) > MAX_ROWS:
        raise ValueError("Receipt items or tax lines exceed the answer limit.")
    return {"marks": marks, "lines": projected, "lines_complete": confirmed, "coverage": coverage}


def build(kind, proposal, fields_now, rows_now, reviewed, corrected, worked_out, tax=None):
    """The answers for a record. proposal: {"fields", "rows"} as Donations.project makes them; fields_now: current_fields; rows_now: the record's rows
    in order; reviewed: confirmed by you; corrected: {critical field: standing correction}; worked_out: fields the app worked out.
    Reviewed: every field with a current value is correct (equal to the proposal) or fixed, the rows too, and the row list is complete. Not reviewed:
    only a field with a standing correction is fixed; everything else, rows included, stays unchecked and never correct. ValueError when nothing is graded."""
    key, columns = ROWS[kind]
    fields = {}
    for name in CRITICAL[kind]:
        shown = fields_now.get(name, proposal["fields"].get(name)) if name not in worked_out else proposal["fields"].get(name)
        state = "unchecked"
        if name not in worked_out and name in fields_now:
            if reviewed:
                state = "correct" if fields_now[name] == proposal["fields"].get(name) else "fixed"
                shown = proposal["fields"].get(name) if state == "correct" else fields_now[name]
            elif corrected.get(name):
                state = "fixed"
        fields[name] = {"value": shown, "state": state}
    current = row_tuples(kind, rows_now)
    rows, rows_state, complete = (None, "unchecked", None) if len(current) > MAX_ROWS else (current, "unchecked", None)
    if rows is not None and reviewed:
        same = Counter(tuple(row[name] for name in columns) for row in current) == Counter(
            tuple(row[name] for name in columns) for row in row_tuples(kind, proposal["rows"]))
        rows_state, complete = "correct" if same else "fixed", True
    extra = {"format": TAX_FORMAT, "tax": tax} if tax else {}
    try:
        answers = Answers.model_validate({**extra, "document_type": kind, "fields": fields, "rows": rows, "rows_state": rows_state, "rows_complete": complete})
    except ValueError:
        raise ValueError("Invalid donation answers. Check the receipt fields and tax evidence.") from None
    if all(answer.state == "unchecked" for answer in answers.fields.values()) and answers.rows_state == "unchecked" and not answers.has_checked_tax():
        raise ValueError(NOTHING_GRADED)
    return answers
