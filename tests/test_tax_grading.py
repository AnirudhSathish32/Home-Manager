"""Independent receipt counts at the normalized candidate boundary (SC-29, 34–36, 39)."""

import pytest

from evals.graders import score
from evals.report import case_pass
from evals.run import grade_case
from home_manager.core.answers import Answers
from test_tax_answer_format import V1, V2, V3, checked, line, receipt


def candidate():
    return dict(receipt_kind="general", merchant="STORE", purchase_date="2026-01-01", currency="USD",
                subtotal_minor=2082, tax_minor=130, total_minor=2212,
                items=[dict(description=f"{key} ITEM", line_total_minor=n, tax_code=mark)
                       for key, n, mark in zip("ABCD", [1000, 500, 382, 200], "XXRN")],
                tax_lines=[dict(code="TAX1", rate_text="7.75", taxable_minor=1500, amount_minor=116),
                           dict(code="TAX2", rate_text="3.75%", taxable_minor=382, amount_minor=14)])


def evaluate(data, record):
    details = {}
    grades = grade_case(None, Answers.model_validate(data), record, details)
    return grades, details.get("receipt_tax")


def count(right, checked):
    return {"right": right, "checked": checked}


def test_legacy_and_ordinary_scores():
    record = candidate()
    record["items"][0]["tax_code"] = "XX"
    legacy, absent = evaluate(receipt(V2), record)
    assert absent is None
    assert legacy["rows"] == dict(scored=True, expected=4, predicted=4, matched=4, missing=0,
                                  extra=0, duplicate=0, description_errors=0)
    assert legacy["document"] == dict(checked_fields=8, fully_checked=True, perfect=True)
    assert score(legacy) == 1 and case_pass(dict(status="ok", grades=legacy))
    old, absent = evaluate(receipt(V1), record)
    assert absent is None and not old["fields"]["receipt_kind"]["checked"]
    data = receipt(V3)
    grades, counts = evaluate(data, record)
    assert grades == legacy and counts["marks"] == count(3, 4)
    assert evaluate(data, None)[1] is None
    del data["tax"]
    assert evaluate(data, record) == (legacy, None)


def test_duplicate_occurrences_before_filtering():
    data, record = receipt(V3), candidate()
    data["rows"] = [dict(description="ITEM", line_total_minor=500) for _ in range(2)]
    data["tax"].update(marks=[dict(row=i, **checked(mark)) for i, mark in enumerate("XR")],
                       lines=[line("TAX", "5%", 500, 25), line("TAX", "2%", 500, 10)], coverage=[])
    record["items"] = [dict(description="ITEM", line_total_minor=500, tax_code=mark) for mark in "RX"]
    record["tax_lines"] = [dict(code="t ax", rate_text=rate, taxable_minor=500, amount_minor=n)
                           for rate, n in [("5", 25), ("3", 10)]]
    grades, counts = evaluate(data, record)
    assert grades["rows"]["matched"] == 2
    assert counts == dict(marks=count(0, 2), components=dict(code=count(2, 2), rate_text=count(1, 2),
                          taxable_minor=count(2, 2), amount_minor=count(2, 2)),
                          lines=dict(expected=2, predicted=2, missing=0, extra=0),
                          coverage=dict(checked=0, predicted=0, missing=0, right=0))
    data["tax"]["marks"][0]["state"] = "unchecked"
    for entry in data["tax"]["lines"]:
        for component in entry.values():
            component["state"] = "unchecked"
    data["tax"]["lines"][1]["amount_minor"]["state"] = "fixed"
    _, counts = evaluate(data, record)
    assert counts["marks"] == count(0, 1)
    assert counts["components"] == dict(code=count(0, 0), rate_text=count(0, 0),
                                       taxable_minor=count(0, 0), amount_minor=count(1, 1))


def test_reorder_and_relabel():
    data, record = receipt(V3), candidate()
    record["items"].reverse()
    record["tax_lines"].reverse()
    record["tax_coverage"] = {" x ": [1], "R": [0], "N": []}
    _, counts = evaluate(data, record)
    assert counts["marks"] == count(4, 4)
    assert counts["components"]["rate_text"] == count(2, 2)
    assert counts["coverage"]["right"] == 3
    record["tax_lines"][0]["code"] = "OTHER"
    record["tax_coverage"]["N"] = [0]
    _, counts = evaluate(data, record)
    assert all(value == count(1, 2) for value in counts["components"].values())
    assert counts["lines"] == dict(expected=2, predicted=2, missing=1, extra=1)
    assert counts["coverage"]["right"] == 1


def test_checked_blanks_require_existing_targets():
    data, record = receipt(V3), candidate()
    data.update(rows_state="unchecked", rows_complete=None)
    data["tax"].update(marks=[dict(row=2, state="fixed", value=None)], coverage=[],
                       lines=[line("TAX1", None, None, None)], lines_complete=False)
    record["items"][2]["tax_code"] = None
    record["tax_lines"][0]["taxable_minor"] = 0
    grades, counts = evaluate(data, record)
    assert grades["rows"] == {"scored": False} and counts["marks"] == count(1, 1)
    assert counts["components"]["taxable_minor"] == count(0, 1)
    record["tax_lines"][0]["taxable_minor"] = None
    assert evaluate(data, record)[1]["components"]["taxable_minor"] == count(1, 1)
    record["items"][2]["description"] = "C ITEM INC"
    record["tax_lines"] = []
    _, counts = evaluate(data, record)
    assert counts["marks"] == count(0, 1)
    assert counts["components"]["taxable_minor"] == count(0, 1)
    data["tax"]["lines"][0]["taxable_minor"]["state"] = "unchecked"
    assert evaluate(data, record)[1]["components"]["taxable_minor"] == count(0, 0)


@pytest.mark.parametrize("predictions,predicted,missing,right", [
    (None, 0, 3, 0), ({"X": [0], "R": [0]}, 2, 1, 1), ({"X": [0], "R": [1], "N": []}, 3, 0, 3),
])
def test_coverage(predictions, predicted, missing, right):
    data, record = receipt(V3), candidate()
    if predictions is not None:
        record["tax_coverage"] = predictions
    grades, counts = evaluate(data, record)
    assert grades == evaluate(receipt(V2), record)[0]
    assert counts["coverage"] == dict(checked=3, predicted=predicted, missing=missing, right=right)
    data["tax"]["coverage"] = []
    assert evaluate(data, record)[1]["coverage"] == dict(checked=0, predicted=0, missing=0, right=0)


def test_multiple_targets():
    data, record = receipt(V3), candidate()
    data["tax"]["coverage"] = [dict(mark="X", lines=[0, 1])]
    assert evaluate(data, record)[1]["coverage"]["missing"] == 1
    for refs, right in [([1, 0], 1), ([0], 0)]:
        record["tax_coverage"] = {"X": refs}
        assert evaluate(data, record)[1]["coverage"] == dict(checked=1, predicted=1, missing=0, right=right)


def test_list_membership_only_when_complete():
    data, record = receipt(V3), candidate()
    data["tax"].update(coverage=[], lines_complete=False)
    data["tax"]["lines"].pop()
    assert "lines" not in evaluate(data, record)[1]
    data["tax"]["lines_complete"] = True
    assert evaluate(data, record)[1]["lines"] == dict(expected=1, predicted=2, missing=0, extra=1)
    assert evaluate(data, dict(record, tax_lines=[]))[1]["lines"] == dict(expected=1, predicted=0, missing=1, extra=0)
    data["tax"]["lines"] = []
    assert evaluate(data, record)[1]["lines"] == dict(expected=0, predicted=2, missing=0, extra=2)


@pytest.mark.parametrize("bad", ["NaN", "sNaN", "Infinity", "7,75", "7.7,5", "7.75%%", "775e-2", "", [], 0, False])
def test_malformed_candidate_tax_values_never_match_blanks(bad):
    data, record = receipt(V3), candidate()
    data["tax"]["marks"][0]["value"] = None
    data["tax"]["lines"][1]["rate_text"]["value"] = None
    record["items"][0]["tax_code"] = 0
    record["tax_coverage"] = {1: []}
    for entry in record["tax_lines"]:
        entry["rate_text"] = bad
    _, counts = evaluate(data, record)
    assert counts["components"]["rate_text"] == count(0, 2)
    assert counts["marks"] == count(3, 4)
    assert counts["coverage"]["missing"] == 3
    record["tax_lines"][0]["code"] = ["TAX1"]
    assert evaluate(data, record)[1]["components"]["code"] == count(1, 2)


def test_loop_a_rate_grammar_preserves_precision():
    data, record = receipt(V3), candidate()
    data["tax"]["lines"][0]["rate_text"]["value"] = "+7.75" + "0" * 500 + "%"
    record["tax_lines"][1]["rate_text"] = "+3.750%"
    assert evaluate(data, record)[1]["components"]["rate_text"] == count(2, 2)
