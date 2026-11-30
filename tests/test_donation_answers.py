"""Answers built from a record's review (documents/donation_answers.py), on plain synthetic data: no database, no models."""

import pytest

from home_manager.core.answers import CRITICAL, MAX_ROWS
from home_manager.documents.donation_answers import (
    NOTHING_GRADED,
    amount_due_worked_out,
    build,
    current_fields,
    printed,
    standing,
    standing_fields,
    worked_out_fields,
)
from home_manager.documents.donations import Donations
from home_manager.finance.ledger import UNDO_REASON

RECEIPT = {"receipt_kind": "dining", "merchant": "Corner Deli", "purchase_date": "2026-09-22", "currency": "USD", "subtotal_minor": 1150, "tax_minor": 99, "tip_minor": None,
           "total_minor": 1249, "items": [{"description": "LATTE", "line_total_minor": 350}, {"description": "LATTE", "line_total_minor": 350},
                                          {"description": "SANDWICH", "line_total_minor": 450}]}
NAMES = {"merchant": "Corner Deli"}


def change(value, previous, reason=None):
    return {"value": value, "previous": previous, "reason": reason}


def proposal(kind="receipt", record=RECEIPT):
    return Donations.project(kind, record)


def columns(**changes):
    return {**{name: RECEIPT[name] for name in CRITICAL["receipt"] if name != "merchant"}, **changes}


def built(reviewed=True, corrected=None, worked_out=(), texts=None, names=NAMES, rows=None, **changes):
    """build() for a receipt whose current values are the proposal's, except `changes` (column values)."""
    fields = current_fields("receipt", proposal()["fields"], columns(**changes), names, texts or {}, list(worked_out))
    return build("receipt", proposal(), fields, RECEIPT["items"] if rows is None else rows, reviewed, corrected or {}, list(worked_out))


def states(answers):
    return {name: (answer.value, answer.state) for name, answer in answers.fields.items()}


# Corrections that stand ----------------------------------------------------------------------------------------------------------

def test_a_correction_stands_unless_the_latest_undoes_it_back_to_the_first_value():
    assert standing([]) is False
    assert standing([change("12.99", "12.49")]) is True
    assert standing([change("12.99", "12.49"), change("12.49", "12.99", UNDO_REASON)]) is False  # Undone to what the first replaced.
    assert standing([change("12.99", "12.49"), change("13.50", "12.99"), change("12.99", "13.50", UNDO_REASON)]) is True  # Undone to a later value.
    assert standing([change("12.99", "12.49"), change("12.49", "12.99", UNDO_REASON), change("14.00", "12.49")]) is True  # Typed again after the undo.


def test_standing_fields_read_each_correctable_critical_field_and_never_the_currency():
    found = standing_fields("receipt", {"total": [change("12.99", "12.49")], "tip": [change("1.00", None), change(None, "1.00", UNDO_REASON)]})
    assert found["total_minor"] is True and found["tip_minor"] is False and "currency" not in found
    assert standing_fields("bill", {"merchant": [change("Acme", "ACME")]})["provider"] is True
    assert standing_fields("paystub", {"payer": [change("Acme", "ACME")], "net_pay": [change("1.00", "2.00")]})["net_pay_minor"] is True


# Values the app worked out ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("kind", "flags", "expected"), [
    ("receipt", {"tip_worked_out": True, "subtotal_unprinted": False}, ["tip_minor"]),
    ("receipt", {"tip_worked_out": True, "subtotal_unprinted": True}, ["subtotal_minor", "tip_minor"]),  # In the order the fields are shown.
    ("bill", {"new_charges_unprinted": True, "amount_due_worked_out": True}, ["amount_due_minor", "total_minor"]),
    ("bill", {"new_charges_unprinted": False, "amount_due_worked_out": True}, ["amount_due_minor"]),
    ("paystub", {"taxes_worked_out": True, "deductions_worked_out": False}, ["taxes_minor"]),
    ("paystub", {"taxes_worked_out": False, "deductions_worked_out": True}, ["deductions_minor"]),
    ("receipt", {"taxes_worked_out": True, "amount_due_worked_out": True}, []),  # Another kind's flags never apply.
    ("paystub", {}, [])])
def test_worked_out_fields_follow_p2s_table(kind, flags, expected):
    assert worked_out_fields(kind, flags, {}) == expected
    assert all(name in CRITICAL[kind] for name in worked_out_fields(kind, flags, {}))


def test_a_standing_correction_ends_worked_out_and_undo_back_to_the_first_value_brings_it_back():
    flags = {"tip_worked_out": True, "subtotal_unprinted": True}
    assert worked_out_fields("receipt", flags, standing_fields("receipt", {"tip": [change("5.00", "3.00")]})) == ["subtotal_minor"]
    undone = standing_fields("receipt", {"tip": [change("5.00", "3.00"), change("3.00", "5.00", UNDO_REASON)]})
    assert worked_out_fields("receipt", flags, undone) == ["subtotal_minor", "tip_minor"]


def header(**fields):
    return {name: {"value": text, "status": status, "evidence": [{"line_id": line, "quote": text} for line in lines]}
            for name, (text, status, lines) in fields.items()}


def test_a_value_is_printed_only_when_the_header_holds_exactly_it_as_a_proposal():
    head = header(subtotal=("11.50", "proposed", ["line-4"]), tax=("0.99", "missing", []), total=("$12.49", "proposed", ["line-6"]),
                  new_charges=("garbled", "proposed", ["line-7"]))
    assert printed(head, ("subtotal",), 1150, "USD") is True
    assert printed(head, ("subtotal",), 1151, "USD") is False  # Another amount: the app substituted its own.
    assert printed(head, ("tax",), 99, "USD") is False  # Missing.
    assert printed(head, ("total",), 1249, "USD") is True  # The currency symbol is part of the printing.
    assert printed(head, ("new_charges",), 100, "USD") is False  # Doesn't convert.
    assert printed(head, ("subtotal",), 1150, None) is False and printed(None, ("subtotal",), 1150, "USD") is False and printed({}, ("subtotal",), 0, "USD") is False
    assert printed(head, ("new_charges", "subtotal"), 1150, "USD") is True  # Any of the names.
    # A return's amounts are signed; the printing is compared as a magnitude.
    assert printed(header(subtotal=("25.00", "proposed", ["line-6"])), ("subtotal",), -2500, "USD") is True


def test_an_amount_due_is_worked_out_by_its_flag_a_missing_printing_or_a_line_shared_with_the_new_charges():
    both = header(amount_due=("79.99", "proposed", ["line-10"]), new_charges=("67.99", "proposed", ["line-9"]))
    assert amount_due_worked_out(both, {}, 7999, "USD") is False  # Both printed, on lines of their own.
    assert amount_due_worked_out(both, {"amount_due_worked_out": {"previous_balance": "12.00"}}, 7999, "USD") is True  # FR-142 b's flag.
    assert amount_due_worked_out(both, {}, 6799, "USD") is True  # Set to the held new charges: the header prints another amount.
    assert amount_due_worked_out(header(new_charges=("67.99", "proposed", ["line-9"])), {}, 6799, "USD") is True  # No amount due printed.
    one_piece = header(amount_due=("67.99", "proposed", ["line-9"]), new_charges=("67.99", "proposed", ["line-9"]))
    assert amount_due_worked_out(one_piece, {}, 6799, "USD") is True  # The bill engine's one-piece FR-142 b: equal, citing the new charges' line.
    assert amount_due_worked_out(header(balance_due=("40.00", "proposed", ["line-3"])), {}, 4000, "USD") is False  # An invoice's balance due.
    assert amount_due_worked_out(both, {}, None, "USD") is False  # Nothing stored: nothing was worked out.


# Current values ----------------------------------------------------------------------------------------------------------------------

def test_a_name_has_a_current_value_only_when_a_correction_or_the_same_identity_explains_it():
    fields = proposal()["fields"]
    same = current_fields("receipt", fields, columns(), {"merchant": "CORNER DELI #12 INC"}, {}, [])
    assert same["merchant"] == "Corner Deli"  # Same identity: the document's own text, not the ledger's spelling.
    other = current_fields("receipt", fields, columns(), {"merchant": "Big Grocer Store 99"}, {}, [])
    assert "merchant" not in other  # Another receipt's name: never guessed.
    typed = current_fields("receipt", fields, columns(), {"merchant": "Big Grocer Store 99"}, {"merchant": "  Big Grocer  "}, [])
    assert typed["merchant"] == "Big Grocer"  # A standing correction's text, cleaned like any answer.
    assert "merchant" not in current_fields("receipt", fields, columns(), {"merchant": None}, {}, [])


def test_a_worked_out_field_and_an_unreadable_column_have_no_current_value_or_none():
    fields = current_fields("receipt", proposal()["fields"], columns(tip_minor=300, purchase_date="22/09/2026"), NAMES, {}, ["tip_minor"])
    assert "tip_minor" not in fields and fields["purchase_date"] is None  # An invalid column is cleaned to none, as project() cleans the proposal.


# Reviewed records ----------------------------------------------------------------------------------------------------------------------

def test_a_confirmed_untouched_record_is_correct_everywhere_with_complete_rows_and_a_none_is_graded():
    answers = built()
    assert states(answers) == {"receipt_kind": ("dining", "correct"), "merchant": ("Corner Deli", "correct"), "purchase_date": ("2026-09-22", "correct"),
                               "currency": ("USD", "correct"), "subtotal_minor": (1150, "correct"), "tax_minor": (99, "correct"),
                               "tip_minor": (None, "correct"),  # Not printed is an answer.
                               "total_minor": (1249, "correct")}
    assert (answers.rows_state, answers.rows_complete, answers.rows) == ("correct", True, [
        {"description": "LATTE", "line_total_minor": 350}, {"description": "LATTE", "line_total_minor": 350}, {"description": "SANDWICH", "line_total_minor": 450}])


def test_a_confirmed_record_is_fixed_where_its_value_differs_and_keeps_the_new_value():
    answers = built(total_minor=1299, tip_minor=200)
    assert states(answers)["total_minor"] == (1299, "fixed") and states(answers)["tip_minor"] == (200, "fixed")
    assert states(answers)["tax_minor"] == (99, "correct")


def test_worked_out_and_unnamed_fields_stay_unchecked_with_the_proposals_value_on_a_confirmed_record():
    answers = built(worked_out=["tip_minor", "subtotal_minor"], names={"merchant": "Big Grocer Store 99"}, tip_minor=300)
    assert states(answers)["tip_minor"] == (None, "unchecked") and states(answers)["subtotal_minor"] == (1150, "unchecked")
    assert states(answers)["merchant"] == ("Corner Deli", "unchecked")
    assert states(answers)["total_minor"] == (1249, "correct")


def test_rows_are_compared_as_a_multiset_so_order_is_ignored_and_duplicates_count():
    reordered = RECEIPT["items"][::-1]
    assert built(rows=reordered).rows_state == "correct"
    fewer = built(rows=RECEIPT["items"][1:])  # One LATTE deleted.
    assert fewer.rows_state == "fixed" and len(fewer.rows) == 2 and fewer.rows_complete is True
    edited = built(rows=[{"description": "LATTE", "line_total_minor": 350}, {"description": "LATTE", "line_total_minor": 350},
                         {"description": "SANDWICH", "line_total_minor": 600}])
    assert edited.rows_state == "fixed"
    doubled = built(rows=[*RECEIPT["items"], RECEIPT["items"][0]])
    assert doubled.rows_state == "fixed"  # A third LATTE is a different multiset.


def test_a_row_without_a_description_is_called_no_description_on_both_sides():
    record = {**RECEIPT, "items": [{"description": None, "line_total_minor": 100}, {"description": "TEA", "line_total_minor": 200}]}
    fields = current_fields("receipt", proposal("receipt", record)["fields"], columns(), NAMES, {}, [])
    answers = build("receipt", proposal("receipt", record), fields, [{"description": "", "line_total_minor": 100}, {"description": "TEA", "line_total_minor": 200}],
                    True, {}, [])
    assert answers.rows[0]["description"] == "(no description)" and answers.rows_state == "correct"


def test_more_than_max_rows_leave_the_rows_unchecked_on_either_kind_of_record():
    many = [{"description": f"ITEM {number}", "line_total_minor": 1} for number in range(MAX_ROWS + 1)]
    for reviewed in (True, False):
        answers = built(reviewed=reviewed, corrected={"total_minor": True}, rows=many, total_minor=1300)
        assert answers.rows is None and answers.rows_state == "unchecked" and answers.rows_complete is None
    exact = [{"description": f"ITEM {number}", "line_total_minor": 1} for number in range(MAX_ROWS)]
    assert built(rows=exact).rows_state == "fixed" and len(built(rows=exact).rows) == MAX_ROWS


# Records you haven't confirmed -----------------------------------------------------------------------------------------------------------

def test_an_unconfirmed_record_grades_only_fields_with_a_standing_correction_and_never_says_correct():
    answers = built(reviewed=False, corrected={"total_minor": True}, total_minor=1299)
    assert states(answers)["total_minor"] == (1299, "fixed")
    assert {state for name, (_, state) in states(answers).items() if name != "total_minor"} == {"unchecked"}
    assert answers.rows_state == "unchecked" and answers.rows_complete is None and len(answers.rows) == 3  # The rows as an unchecked prefill.
    # A correction that types the proposal's own value is still the person's answer.
    assert states(built(reviewed=False, corrected={"tax_minor": True}))["tax_minor"] == (99, "fixed")


def test_a_corrected_name_is_fixed_with_the_correction_text_on_an_unconfirmed_record():
    answers = built(reviewed=False, corrected={"merchant": True}, texts={"merchant": "Big Grocer"}, names={"merchant": "Big Grocer"})
    assert states(answers)["merchant"] == ("Big Grocer", "fixed") and states(answers)["total_minor"] == (1249, "unchecked")


def test_an_unconfirmed_record_with_no_standing_correction_grades_nothing():
    with pytest.raises(ValueError, match=NOTHING_GRADED):
        built(reviewed=False)
    with pytest.raises(ValueError, match="Check it field by field"):
        built(reviewed=False, corrected={"total_minor": False})  # Undone to the first value: it doesn't stand.


def test_a_worked_out_field_is_never_correct_even_when_the_record_is_unconfirmed_and_corrected_elsewhere():
    answers = built(reviewed=False, corrected={"merchant": True}, texts={"merchant": "Big Grocer"}, worked_out=["tip_minor"], tip_minor=300)
    assert states(answers)["tip_minor"] == (None, "unchecked")
    with pytest.raises(ValueError):
        built(reviewed=False, worked_out=["tip_minor"], tip_minor=300)


def test_bills_and_pay_stubs_build_with_their_own_columns_and_row_shapes():
    bill = {"provider": "ACME WIRELESS", "issue_date": "2026-08-01", "due_date": "2026-08-22", "currency": "USD", "amount_due_minor": 7999, "total_minor": 6799,
            "items": [{"description": "Unlimited", "line_total_minor": 4000, "line_holder": "Alex"}, {"description": "Taxes", "line_total_minor": 1800, "line_holder": None}]}
    both = {"issue_date": "2026-08-01", "due_date": "2026-08-22", "currency": "USD", "amount_due_minor": 7999, "total_minor": 6799}
    fields = current_fields("bill", proposal("bill", bill)["fields"], both, {"provider": "Acme Wireless"}, {}, [])
    answers = build("bill", proposal("bill", bill), fields, bill["items"], True, {}, [])
    assert answers.fields["provider"].state == "correct" and answers.rows[0]["line_holder"] == "Alex" and answers.rows_state == "correct"
    stub = {"payer_or_employer": "Acme", "pay_date": "2026-09-15", "period_start": None, "period_end": None, "currency": "USD", "gross_pay_minor": 5200000,
            "net_pay_minor": 4000000, "taxes_minor": None, "deductions_minor": None, "gross_pay_ytd_minor": 5200000, "net_pay_ytd_minor": 4000000,
            "lines": [{"description": "Regular pay", "line_group": "earnings", "current_minor": 5200000, "ytd_minor": 5200000}]}
    current = {name: stub[name] for name in CRITICAL["paystub"] if name != "payer_or_employer"}
    fields = current_fields("paystub", proposal("paystub", stub)["fields"], {**current, "net_pay_minor": 3900000}, {"payer_or_employer": "ACME"}, {}, ["taxes_minor"])
    answers = build("paystub", proposal("paystub", stub), fields, stub["lines"], True, {}, ["taxes_minor"])
    assert answers.fields["net_pay_minor"].state == "fixed" and answers.fields["net_pay_minor"].value == 3900000
    assert answers.fields["taxes_minor"].state == "unchecked" and answers.fields["deductions_minor"].state == "correct"  # Worked out vs nothing shown.
    assert answers.fields["payer_or_employer"].state == "correct" and answers.rows_state == "correct"
