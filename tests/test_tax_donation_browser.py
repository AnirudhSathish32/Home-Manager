"""Source-side tax confirmation on the real document page."""

import os

import pytest

from seed_documents import document_server
from test_tax_donation_review import seed_tax


@pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in local browser test")
@pytest.mark.parametrize("blank", [False, True])
def test_confirmation(tmp_path, blank):
    playwright = pytest.importorskip("playwright.sync_api")
    with document_server(tmp_path, "tax-test", seed=lambda m, model: seed_tax(m, model, blank)) as (base, ids, manager):
        with playwright.sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            context.tracing.start(screenshots=True, snapshots=True)
            page = context.new_page()
            expect = playwright.expect
            try:
                page.goto(f"{base}/#token=tax-test")
                expect(page.locator("#nav-home")).to_be_visible()
                page.goto(f"{base}/#/documents/{ids['tax_doc']}")
                review = page.get_by_role("button", name="Review tax evidence")
                review.click()
                marks = page.get_by_role("table", name="Item marks").locator("tbody td:last-child")
                expect(marks).to_have_text(["Blank"] * 4 if blank else ["X", "X", "R", "N"])
                confirm = page.get_by_role("button", name="Confirm tax evidence")
                box = confirm.bounding_box()
                assert box["y"] + box["height"] <= 768
                assert page.locator("#doc2-viewer").bounding_box()["x"] < box["x"]
                if blank:
                    expect(page.locator(".tax-review")).to_contain_text("No coded tax lines.")
                    other = context.new_page()
                    other.goto(f"{base}/#token=tax-test")
                    expect(other.locator("#nav-home")).to_be_visible()
                    other.evaluate("rid => api('/api/receipts/' + rid + '/items/3', {method:'PATCH', body:JSON.stringify({tax_code:'R'})})", ids["rid"])
                    confirm.click()
                    expect(page.locator(".tax-review")).to_contain_text("The receipt changed")
                    expect(marks.nth(2)).to_have_text("R")
                else:
                    expect(page.get_by_role("table", name="Coded tax lines").locator("tbody td")).to_have_text(
                        ["TAX1", "7.750", "15.00 USD", "1.16 USD", "TAX2", "3.750", "3.82 USD", "0.14 USD"])
                page.set_viewport_size({"width": 1440, "height": 900})
                box = confirm.bounding_box()
                assert box["y"] + box["height"] <= 900
                confirm.click()
                expect(page.locator(".tax-review")).to_contain_text("Tax evidence confirmed")
                page.reload()
                review.click()
                expect(page.locator(".tax-review")).to_contain_text("Tax evidence confirmed")
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.get_by_role("button", name="Back to record").click()
                expect(review).to_be_visible()
            finally:
                context.tracing.stop(path=tmp_path / "confirmation.zip")
                browser.close()


@pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in local browser test")
def test_locked_tax(tmp_path):
    from test_receipt_tax_evidence import CHOICE

    def seed(manager, model):
        rid = seed_tax(manager, model)["rid"]
        service = manager.donations()
        service.tax_review(rid, service.tax_review(rid)["version"])
        manager.ledger.set_tax_coverage(rid, **CHOICE)
        return {"check": service.donate("receipt", rid)["id"]}

    playwright = pytest.importorskip("playwright.sync_api")
    with document_server(tmp_path, "locked", seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        try:
            page.goto(f"{base}/#token=locked")
            playwright.expect(page.locator("#nav-home")).to_be_visible()
            page.goto(f"{base}/#/donate/{ids['check']}")
            section = page.locator(".donate-locked-tax")
            for text in ["Item 3 · C ITEM · Mark R · Correct", "Line 2 · TAX2 · Correct", "0.14 USD · Correct",
                         "Complete list", "X · Line 1 (TAX1)", "N · None"]:
                playwright.expect(section).to_contain_text(text)
            assert section.inner_text().count("Correct") == 12
            assert not section.locator("button,input,select").count()
        finally:
            browser.close()
