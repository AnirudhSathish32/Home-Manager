"""Independent coverage and suggestion arithmetic, in minor units."""

import pytest

from home_manager.finance.splits import suggest_coverage, tax_parts


def item(mark, amount, discount=0):
    return {"tax_code": mark, "line_total_minor": amount, "discount_minor": discount}


def line(ref, amount, marks=("X",), rate="5", taxable=None):
    return {"code": "TAX", "ref": ref, "amount": amount, "rate_text": rate, "taxable": taxable,
            "covers": {"marks": list(marks), "none": ["N"]}}


def test_whole_marks_overlap_and_independent_duplicate_lines():
    items = [item(" x ", 1000), item("N", 300), item("XY", 200), item(None, 100)]
    lines = [line("a", 40), line("b", 10)]
    plan = tax_parts(items, 50, lines, "tax_lines")
    assert plan.parts == [(40, [1000, 0, 0, 0], "TAX"), (10, [1000, 0, 0, 0], "TAX (2nd)")]
    assert plan.lines == {0: ["a", "b"]}
    assert len(plan.issues) == 1 and "Item 3's tax code XY" in plan.issues[0]
    plan.lines[0].clear()
    assert tax_parts(items, 50, lines, "tax_lines").lines == {0: ["a", "b"]}
    lines[1]["covers"] = None
    legacy = tax_parts([item("TAX", 100)], 50, lines, "tax_lines")
    assert legacy.parts == [(50, [100], "TAX")] and legacy.lines is None


@pytest.mark.parametrize("second,reason", [
    (line("b", 10, []), "TAX (2nd) tax line has no items"),
    (line("b", 11), "don't add up"), (line("b", None), "couldn't be read"),
])
def test_fallback(second, reason):
    plan = tax_parts([dict(item("X", 100), taxed=True), item("N", 200)], 50, [line("a", 40), second], "tax_lines")
    assert not plan.by_code and plan.lines is None and plan.parts == [(50, [100, 0], None)]
    assert reason in plan.issues[0]


@pytest.mark.parametrize("amount", [2, 3])
def test_suggest_half_even_or_up_on_discounted_returns(amount):
    assert suggest_coverage([item("A", -120, 20)], [line("a", amount, rate="2.5%", taxable=100)]) == {
        "coverage": {"a": ["A"]}, "none": []}


def test_unique_suggestion_and_nine_marks():
    items = [item("X", 1000), item("X", 500), item("R", 382), item("N", 200)]
    lines = [line("a", 116, rate="7.750", taxable=1500), line("b", 14, rate="3.750", taxable=382)]
    for _ in range(2):
        assert suggest_coverage(items, lines) == {"coverage": {"a": ["X"], "b": ["R"]}, "none": ["N"]}
    many = [item(str(i), 100 * 2**i) for i in range(9)]
    assert suggest_coverage(many, [line("a", 1280)])["coverage"] == {"a": ["8"]}


def test_no_fit_or_missing_data_takes_precedence_over_ambiguity():
    items = [item("X", 1000), item("Y", 1000)]
    first = line("a", 50)
    assert "More than one" in suggest_coverage(items, [first])["message"]
    for second in (line("b", None), line("b", 50, rate=None)):
        assert "rate and an amount" in suggest_coverage(items, [first, second])["message"]
    assert "No assignment" in suggest_coverage(items, [first, line("b", 50, taxable=999)])["message"]
