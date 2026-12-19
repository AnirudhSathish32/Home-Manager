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


@pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in local browser test")
@pytest.mark.parametrize("built", [True, False])
def test_sc33_manual_tax(tmp_path, built):
    from donation_fixtures import snapshot
    from test_receipt_tax_evidence import CHOICE, T2
    from test_tax_donation_review import export_one

    def seed(manager, model):
        ids = seed_tax(manager, model)
        rid = ids["rid"]
        service = manager.donations()
        if built:
            manager.ledger.correct_tax_line(rid, T2, {"rate": "3.76"})
            service.tax_review(rid, service.tax_review(rid)["version"])
            manager.ledger.set_tax_coverage(rid, **CHOICE)
            ids["check"] = service.donate("receipt", rid)["id"]
        else:
            manager.ledger.review("receipt", rid, "needs_review")
        return ids

    pw = pytest.importorskip("playwright.sync_api")
    with document_server(tmp_path, "edit", seed=seed) as (base, ids, manager), pw.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(viewport={"width": 1366, "height": 768})
        context.tracing.start(screenshots=True, snapshots=True)
        page = context.new_page()
        service = manager.donations()
        before = snapshot(manager.store)
        expect = pw.expect
        try:
            page.goto(f"{base}/#token=edit")
            expect(page.locator("#nav-home")).to_be_visible()
            if built:
                page.goto(f"{base}/#/donate/{ids['check']}")
                page.locator("#donate-edit-answers").click()
                page.locator("#confirm-cancel").click()
                assert service.row(ids["check"])["built_from"]
                page.locator("#donate-edit-answers").click()
                page.locator("#confirm-accept").click()
            else:
                page.goto(f"{base}/#/documents/{ids['tax_doc']}")
                page.locator("#doc2-donate-check").click()
                expect(page.locator("#donate-start-button")).to_be_visible()
                assert not service.checks()
                page.locator("#donate-start-button").click()
            editor = page.locator(".donate-tax-editor")
            expect(editor).to_be_visible()
            cid = service.checks()[0]["id"]
            marks = editor.locator(".donate-tax-cell")
            lines = editor.locator(".donate-tax-line")
            x = editor.get_by_role("group", name="Coverage for X")
            expect(x.locator("input:checked")).to_have_count(0)
            expect(editor.get_by_label("Every coded tax line")).not_to_be_checked()
            expect(marks.nth(0).locator('[aria-pressed="true"]')).to_have_text("Not checked")
            if built:
                expect(lines.nth(1).locator('[data-state="fixed"][aria-pressed="true"]')).to_have_count(1)
            else:
                marks.nth(0).get_by_text("Correct").click()
                marks.nth(1).locator("input").fill("")
                marks.nth(1).get_by_text("Fixed").click()
            marks.nth(2).locator("input").fill("X")
            marks.nth(2).get_by_text("Fixed").click()
            editor.get_by_text("Add tax line").click()
            county = lines.nth(2).locator(".donate-tax-cell")
            for i, value in [(0, "COUNTY"), (1, "1%"), (3, "0.15")]:
                county.nth(i).locator("input").fill(value)
                county.nth(i).get_by_text("Fixed").click()
            x.locator("input").first.check()
            x.locator("input").last.check()
            county.nth(0).locator("input").fill("County")
            expect(editor.get_by_role("status")).to_contain_text("Assignment cleared")
            expect(county.nth(0).locator('[aria-pressed="true"]')).to_have_text("Not checked")
            rate = county.nth(1)
            rate.get_by_text("Correct").click()
            rate.locator("input").fill("2%")
            county.nth(0).get_by_text("Fixed").click()
            x.locator("input").first.check()
            x.locator("input").last.check()
            editor.get_by_role("group", name="Coverage for N").get_by_text("None").click()
            if not built:
                editor.get_by_label("Every coded tax line").check()
            with page.expect_response(lambda r: r.request.method == "PUT" and "/donations/checks/" in r.url) as saved:
                page.locator("#donate-save").click()
            assert saved.value.ok, saved.value.text()
            page.reload()
            expect(x.locator("input:checked")).to_have_count(2)
            expect(rate.locator("input")).to_have_value("2%")
            expect(rate.locator('[aria-pressed="true"]')).to_have_text("Not checked")
            rate.get_by_text("Fixed").click()
            expect(county.nth(3).locator("input")).to_have_value("0.15")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator("#donate-finish").click()
            expect(page.get_by_text("Blacking out the image", exact=False)).to_be_visible()
            after = snapshot(manager.store)
            # Navigating Home and the viewer also records figure snapshots and document events.
            for table in ("receipts", "receipt_items", "receipt_tax_lines", "category_splits", "record_corrections",
                          "review_events", "transaction_receipt_links", "receipt_rewards"):
                assert after[table] == before[table], table
            manager.ledger.correct_tax_line(ids["rid"], T2, {"rate": "4"})
            answers = export_one(service, cid)[1]
            tax = answers["tax"]
            assert answers["rows_state"] == "unchecked" and tax["lines_complete"] is (not built)
            assert tax["marks"][2] == {"row": 2, "value": "X", "state": "fixed"}
            assert tax["coverage"] == [{"mark": "X", "lines": [0, 2]}, {"mark": "N", "lines": []}]
            assert tax["lines"][2]["rate_text"] == {"state": "fixed", "value": "2%"}
            assert tax["lines"][2]["amount_minor"] == {"state": "fixed", "value": 15}
            assert tax["lines"][2]["taxable_minor"] == {"state": "unchecked", "value": None}
            if built:
                assert tax["lines"][1]["rate_text"] == {"state": "fixed", "value": "3.76"}
            else:
                assert tax["marks"][0]["state"] == "correct"
                assert tax["marks"][1] == {"row": 1, "value": None, "state": "fixed"}
        finally:
            context.tracing.stop(path=tmp_path / "edit.zip")
            browser.close()


@pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in local browser test")
def test_sc39_remove_and_repair(tmp_path):
    from test_tax_donation_review import export_one

    def seed(manager, model):
        rid = seed_tax(manager, model)["rid"]
        return {"cid": manager.donations().start("receipt", rid)["id"]}

    pw = pytest.importorskip("playwright.sync_api")
    with document_server(tmp_path, "remove", seed=seed) as (base, ids, manager), pw.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        try:
            page.goto(f"{base}/#token=remove")
            pw.expect(page.locator("#nav-home")).to_be_visible()
            page.goto(f"{base}/#/donate/{ids['cid']}")
            editor = page.locator(".donate-tax-editor")
            x = editor.get_by_role("group", name="Coverage for X")
            x.locator("input").first.check()
            x.locator("input").last.check()
            editor.get_by_label("Every coded tax line").check()
            editor.get_by_text("Remove line 2").click()
            page.locator("#confirm-accept").click()
            pw.expect(editor.get_by_role("status")).to_contain_text("Assignment cleared for X")
            pw.expect(editor.get_by_label("Every coded tax line")).not_to_be_checked()
            pw.expect(x.locator("input:checked")).to_have_count(0)
            x.locator("input").check()
            for _ in range(2):
                with page.expect_response(lambda r: r.request.method == "PUT" and "/donations/checks/" in r.url) as saved:
                    page.locator("#donate-save").click()
                assert saved.value.ok
                page.reload()
                pw.expect(x.locator("input")).to_be_checked()
            page.locator("#donate-finish").click()
            pw.expect(page.locator("#donate-export")).to_be_visible()
            service = manager.donations()
            assert len(service.checks()) == 1
            tax = export_one(service, ids["cid"])[1]["tax"]
            assert not tax["lines_complete"] and len(tax["lines"]) == 1
            assert tax["coverage"] == [{"mark": "X", "lines": [0]}]
        finally:
            browser.close()
