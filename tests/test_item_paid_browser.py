"""An item's Paid set by hand on the document page: Add a line and a row's Correct (docs/money.md "Item categories and splits"; docs/ui.md
"Add a line"). Synthetic receipts read through the fake model server; the oracle is SQL on receipt_items and category_splits."""

import pytest

from donation_fixtures import record_receipt
from seed_documents import document_server
from test_add_missed_line_browser import CORRECT, open_form
from test_document_v2_browser import open_document, watch_errors
from test_ui_parity import browser_test

TOKEN = "item-paid-browser-test"


def seed(manager, model):
    """A cafe receipt missing its 0.50 line: LATTE 3.50 twice, subtotal 7.50, tax 0.60, total 8.10."""
    found = record_receipt(manager, model, name="missing-cafe.png", merchant="MISSING CAFE", items=(("LATTE", "3.50"), ("LATTE", "3.50")),
                           subtotal="7.50", tax="0.60", total="8.10")
    return {"doc": found["doc_id"], "record": found["record_id"]}


def stored(manager, receipt_id):
    """[(description, paid_minor, its share of the receipt's own split)] by position, and the split's sum."""
    with manager.store.connection() as db:
        rows = [tuple(row) for row in db.execute(
            "SELECT i.description,i.paid_minor,(SELECT sum(amount_minor) FROM category_splits s WHERE s.receipt_item_id=i.id AND s.transaction_id IS NULL) "
            "FROM receipt_items i WHERE i.receipt_id=? ORDER BY i.position", (receipt_id,))]
        total = db.execute("SELECT sum(amount_minor) FROM category_splits WHERE receipt_id=? AND transaction_id IS NULL", (receipt_id,)).fetchone()[0]
    return rows, total


@browser_test
def test_paid_is_set_in_add_a_line_and_in_a_rows_correct_and_a_paid_that_cannot_add_up_is_refused_in_the_form(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        failures = watch_errors(page)
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        open_document(page, base, ids["doc"])

        # Add a line with its Paid: the row says it is yours, and the receipt still adds up to what it paid.
        form = open_form(page, expect)
        expect(form.get_by_label("Paid")).to_have_attribute("aria-describedby", "doc2-add-paid-hint")
        form.get_by_label("Item").fill("Bag fee")
        form.get_by_label("Line total").fill("0.50")
        form.get_by_label("Paid").fill("0.50")
        form.get_by_role("button", name="Save").click()
        bag = page.locator("tr[data-added]", has_text="Bag fee")
        expect(bag.locator("td[data-col=paid]")).to_contain_text("0.50")
        expect(bag.locator("td[data-col=paid]")).to_contain_text("set by you")
        rows, total = stored(manager, ids["record"])
        assert rows[2][:3] == ("Bag fee", 50, 50) and total == 810

        # A row's Correct offers Paid, starting from the Paid shown; saving it sets that item's share and shares the rest.
        correct = page.locator("#doc2-decision").get_by_role("button", **CORRECT)
        if correct.get_attribute("aria-expanded") != "true":
            correct.click()
        first = page.locator("tbody tr", has_text="LATTE").first
        first.get_by_role("button", name="Correct LATTE").click()
        row_form = page.locator(".doc2-row-form")
        paid = row_form.get_by_label("Paid")
        expect(paid).to_have_value("3.80")  # 3.50 with half the 0.60 of tax.
        expect(row_form).to_contain_text("Leave blank to have it worked out from the receipt.")
        paid.fill("3.00")
        row_form.get_by_role("button", name="Save").click()
        expect(page.locator("tbody tr", has_text="LATTE").first.locator("td[data-col=paid]")).to_contain_text("set by you")
        rows, total = stored(manager, ids["record"])
        assert [row[:2] for row in rows] == [("LATTE", 300), ("LATTE", None), ("Bag fee", 50)] and rows[0][2] == 300 and rows[1][2] == 460 and total == 810

        # Paid amounts that can't add up: the form says why and keeps its value; nothing is saved.
        if correct.get_attribute("aria-expanded") != "true":
            correct.click()
        page.locator("tbody tr", has_text="LATTE").nth(1).get_by_role("button", name="Correct LATTE").click()
        row_form = page.locator(".doc2-row-form")
        row_form.get_by_label("Paid").fill("9.00")
        row_form.get_by_role("button", name="Save").click()
        # Every item would have a Paid of yours, and they don't come to 8.10.
        expect(row_form.locator(".error-text")).to_contain_text("The Paid amounts you set don't add up to what this receipt paid (8.10 USD)")
        page.wait_for_timeout(700)  # Past the form's preview delay: the message stays.
        expect(row_form.locator(".error-text")).to_contain_text("don't add up")
        expect(row_form.get_by_label("Paid")).to_have_value("9.00")
        assert stored(manager, ids["record"]) == (rows, total)
        assert failures == []
        browser.close()
