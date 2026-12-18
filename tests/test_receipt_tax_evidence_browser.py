"""Synthetic tax evidence journeys on the document page."""
import pytest

from document_forms_fixtures import amount_on, cite, item, receipt_replies, record_document
from receipt_item_fixtures import tax_line_reply
from seed_documents import document_server
from test_document_v2_browser import NO_OVERFLOW, open_document
from test_receipt_items_browser import launch
from test_receipt_tax_codes import read_again, rows, shares_of, stored
from test_ui_parity import browser_test

TOKEN = "tax-evidence-test"
pytestmark = browser_test


def reading(case):
    many = case == "many"
    goods = [("A", "10.00", "X"), ("B", "10.00", "Y")] if many else [
        ("A", "10.00", "X"), ("B", "5.00", "X"), ("C", "3.82", "R"), ("D", "2.00", "N")]
    taxes = [("L1", "5.000", None, "0.50"), ("L2", "5.000", None, "0.50")] if many else [
        ("TAX1", "7.750", "15.00", "1.16"), ("TAX2", "3.750", "3.82", "0.15" if case == "wrong" else "0.14")]
    if case == "plain":
        goods = [(name, price, "") for name, price, _ in goods]
    if case == "duplicate":
        taxes = [("TAX", rate, base, amount) for _, rate, base, amount in taxes]
    lines = ["SYNTH SUPER", "2026-12-01", *(f"{name} ITEM {price} {mark}" for name, price, mark in goods),
             "SUBTOTAL 20.00" if many else "SUBTOTAL 20.82"]
    if case in ("one", "plain"):
        taxes = []
        lines.append("TAX 1.30")
    lines.extend(f"{label} {rate} % {base or ''} {amount}" for label, rate, base, amount in taxes)
    if case == "wrong":
        lines.append("TAX 1.30")
    lines.append("TOTAL 21.00" if many else "TOTAL 22.12")
    items = [item(lines, f"{name} ITEM", f"{name} ITEM", price, taxed=False, tax_code=mark or None) for name, price, mark in goods]
    tax = {"value": "1.00" if many else "1.30", "status": "proposed",
           "evidence": [entry for label, rate, *_ in taxes for entry in cite(lines, f"{label} {rate}")] or cite(lines, "TAX ")}
    if case == "wrong":
        tax = amount_on(lines, "TAX ")
    summary = {"subtotal": amount_on(lines, "SUBTOTAL"), "tax": tax, "total": amount_on(lines, "TOTAL "),
               "tax_lines": [tax_line_reply(lines, f"{label} {rate}", label, amount, base, rate)
                             for label, rate, base, amount in taxes]}
    return lines, receipt_replies(lines, "grocery", "Synth Super", "SYNTH SUPER", "2026-12-01", summary, items, "groceries")


@pytest.fixture
def receipt_page(tmp_path, request):
    playwright = pytest.importorskip("playwright.sync_api")
    case = request.param

    def seed(manager, model):
        manager.configure_household(manager.household.model_copy(update={"home_currency": "USD", "auto_identify_items": False}))
        doc, parse, run = record_document(manager, model, "tax.png", *reading(case))
        return {"doc": doc, "parse": parse, "rid": run["publication"]["id"], "model": model}

    with document_server(tmp_path, TOKEN, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        expected = (2000, 100, 2100) if case == "many" else (2082, 130, 2212)
        assert stored(manager.store, ids["rid"])[0] == expected
        browser, page, failures = launch(driver)
        page.set_default_timeout(6000)
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        open_document(page, base, ids["doc"]["id"])
        yield page, playwright.expect, manager, ids
        assert failures == []
        browser.close()


def coverage(page):
    page.get_by_text("Tax lines cover…", exact=True).click()
    return page.locator(".doc2-coverage")


def corrections(manager, ids):
    return rows(manager.store, "SELECT field FROM record_corrections WHERE record_type='receipt' AND record_id=?", ids["rid"])


@pytest.mark.parametrize("receipt_page", ["s"], indirect=True)
def test_sc01_02_03_find_suggest_and_save(receipt_page):
    page, expect, manager, ids = receipt_page
    expect(page.locator("thead th[data-col=tax_code]")).to_have_text("Tax code")
    expect(page.locator("tbody td[data-col=tax_code]")).to_have_text(["X", "X", "R", "N"])
    lines = page.locator(".doc2-tax-line")
    expect(lines.locator("th")).to_have_text(["TAX1 · 7.75% on $15.00", "TAX2 · 3.75% on $3.82"])
    expect(lines.locator("[data-col=line_total]")).to_have_text(["$1.16", "$0.14"])
    expect(lines.get_by_text("Correct", exact=True)).to_have_count(2)
    expect(lines.get_by_text("Find", exact=True)).to_have_count(2)
    expect(page.locator(".item-warning", has_text="TAX1 tax line has no items")).to_be_visible()
    page.get_by_role("button", name="Find TAX2 tax line").click()
    expect(page.locator("#doc2-viewer .sv-line.selected")).to_contain_text("TAX2 3.750")
    form = coverage(page)
    form.get_by_text("Suggest", exact=True).click()
    expect(form.locator("label:has(:checked)")).to_have_text(["X", "R", "N"])
    assert not corrections(manager, ids)
    for width in (390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate(NO_OVERFLOW)
    form.get_by_text("Save", exact=True).click()
    expect(page.locator("tbody td[data-col=paid]")).to_contain_text(["$10.77", "$5.39", "$3.96", "$2.00"])
    assert corrections(manager, ids) == [("tax_coverage",)]
    assert shares_of(manager.store, ids["rid"])[0] == [1077, 539, 396, 200]
    expect(coverage(page).locator("label:has(:checked)")).to_have_text(["X", "R", "N"])
    page.locator("#doc2-decision").get_by_role("button", name="Correct…", exact=True).click()
    page.get_by_role("button", name="Correct D ITEM", exact=True).click()
    row = page.locator(".doc2-row-form")
    row.get_by_label("Tax code", exact=True).fill("")
    row.get_by_text("Save", exact=True).click()
    expect(page.locator("tbody td[data-col=tax_code]")).to_have_text(["X", "X", "R", ""])


@pytest.mark.parametrize("receipt_page", ["many"], indirect=True)
def test_sc04_ambiguous_suggestion_preserves_choices(receipt_page):
    page, expect, manager, ids = receipt_page
    form = coverage(page)
    form.get_by_label("Y", exact=True).first.check()
    form.get_by_text("Suggest", exact=True).click()
    expect(form).to_contain_text("More than one assignment fits; choose by hand.")
    expect(form.locator("label:has(:checked)")).to_have_text(["Y"])
    assert not corrections(manager, ids)


@pytest.mark.parametrize("receipt_page", ["wrong"], indirect=True)
def test_sc08_09_correct_and_undo_held(receipt_page):
    page, expect, manager, ids = receipt_page
    form = coverage(page)
    for group, mark in zip(form.locator("fieldset").all(), "XRN", strict=True):
        group.get_by_label(mark, exact=True).check()
    form.get_by_text("Save", exact=True).click()
    expect(form.locator("form")).to_be_hidden()
    expect(page.locator(".item-warning", has_text="don't add up")).to_be_visible()
    page.get_by_role("button", name="Correct TAX2 tax line").click()
    editor = page.locator(".cc-form:visible")
    for label in ("Label", "Rate", "Taxable amount", "Amount"):
        expect(editor.get_by_label(label, exact=True)).to_be_visible()
    editor.get_by_label("Amount", exact=True).fill("0.14")
    editor.get_by_text("Save", exact=True).click()
    expect(page.locator(".doc2-tax-line").last).to_contain_text("$0.14")
    expect(page.locator(".item-warning", has_text="don't add up")).to_have_count(0)
    assert shares_of(manager.store, ids["rid"])[0] == [1077, 539, 396, 200]
    _, replies = reading("wrong")
    replies["ReceiptGrocerySummary"][0]["tax_lines"].pop()
    run = read_again(manager, (ids["doc"], ids["parse"]), ids["model"], replies)
    assert run["status"] == "succeeded"
    page.reload()
    held = page.locator(".item-warning", has_text="Your change to tax line TAX2")
    held.get_by_text("Undo", exact=True).click()
    expect(held).to_have_count(0)
    expect(page.locator(".item-warning", has_text="Your choice of which marks")).to_be_visible()


@pytest.mark.parametrize("receipt_page", ["one"], indirect=True)
def test_sc17_23_add_and_remove(receipt_page):
    page, expect, manager, ids = receipt_page
    lines = page.locator(".doc2-tax-line")
    expect(lines).to_have_count(0)
    expect(page.locator(".doc2-coverage")).to_have_count(0)
    for index, values in enumerate([("TAX1", "7.750", "15.00", "1.16"), ("TAX2", "3.750", "3.82", "0.14")], 1):
        page.get_by_text("Add a tax line", exact=True).click()
        editor = page.locator(".cc-form:visible")
        for label, value in zip(("Label", "Rate", "Taxable amount", "Amount"), values):
            editor.get_by_label(label, exact=True).fill(value)
        editor.get_by_text("Save", exact=True).click()
        expect(lines).to_have_count(index)
    expect(lines.get_by_text("Find", exact=True)).to_have_count(0)
    form = coverage(page)
    form.get_by_text("Suggest", exact=True).click()
    expect(form.locator("label:has(:checked)")).to_have_text(["X", "R", "N"])
    form.get_by_text("Save", exact=True).click()
    expect(form.locator("form")).to_be_hidden()
    assert shares_of(manager.store, ids["rid"])[0] == [1077, 539, 396, 200]
    page.get_by_role("button", name="Remove TAX2 tax line").click()
    page.get_by_role("button", name="Remove tax line", exact=True).click()
    expect(lines).to_have_count(1)
    expect(page.locator(".item-warning", has_text="Your choice of which marks")).to_be_visible()
    page.locator(".toast-body", has_text="Tax line removed.").get_by_text("Undo", exact=True).click()
    expect(lines).to_have_count(2)
    assert shares_of(manager.store, ids["rid"])[0] == [1077, 539, 396, 200]


@pytest.mark.parametrize("receipt_page", ["plain"], indirect=True)
def test_sc01_no_tax_code_column_without_marks_or_lines(receipt_page):
    page, expect, _, _ = receipt_page
    expect(page.locator("tbody td[data-col=paid]")).to_have_count(4)
    expect(page.locator("thead th[data-col=tax_code]")).to_have_count(0)


@pytest.mark.parametrize("receipt_page", ["duplicate"], indirect=True)
def test_sc22_duplicate_tax_actions(receipt_page):
    page, expect, _, _ = receipt_page
    for index in (1, 2):
        for action in ("Find", "Correct", "Remove"):
            expect(page.get_by_role("button", name=f"{action} {index}. TAX tax line", exact=True)).to_have_count(1)
    page.get_by_role("button", name="Find 2. TAX tax line").click()
    expect(page.locator("#doc2-viewer .sv-line.selected")).to_contain_text("TAX 3.750")
