"""The browser steps of the receipt and invoice item engine (specs/pdf-table-engine-receipts/test-contract.md), slice SL-09: SC-155 step 2 (an invoice's Printing line
reads `Unit price: 0.085`, the server's text), SC-158 step 5 (Find on a row with a joined line lights both lines; Find on a tax line and on the total light the
printed amounts) and the engine's notes and guesses (FR-155, FR-160, FR-163) shown under a receipt's fields in the same `.doc2-notes` list a bill's use. Opt-in
(RUN_BROWSER_TESTS=1), synthetic data only, following tests/test_bill_engine_browser.py: each file is captured, read and extracted in the served library through
the real services with the contract's `local_model` doubles. The server's side of each step is asserted in tests/test_receipt_engine_record.py and
tests/test_invoice_engine.py.
"""
import os

import pytest

import receipt_engine_fixtures as rf
from test_bill_engine_browser import open_document, read_file
from test_invoice_engine import InvoiceRun, wrong_lines
from test_receipt_engine_record import WORKED, ReceiptRun, groc_stub, online_stub
from test_taxes_v2_browser import served

browser_test = pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in local browser test")
NOTES = "#doc2-panel-record .doc2-notes"


def dine_run(manager, local_model):
    """RC-DINE recorded with STUB-DINE: Burger's row holds a joined side line."""
    run = read_file(manager, local_model, [rf.page_of(rf.dine_items())], "dine.pdf", ReceiptRun)
    items = [run.item("Burger", "Burger", "14.50"), run.item("Fries", "Fries", "4.25"), run.item("+ Cheese", "+ Cheese", "1.00"), run.item("No onions", "No onions", "0.00")]
    summary = {"subtotal": run.value("19.75", "Subtotal"), "tax": run.value("1.63", "Tax"), "tip": run.value("4.00", "Tip"), "total": run.value("27.38", "Total")}
    run.stub("dining", "SYNTH BURGER BAR", items, summary, final=4, category="dining")
    run.extract()
    return run


@browser_test
def test_sc155_step2_the_page_reads_the_unit_price_as_printed_text(tmp_path, local_model):
    """INV-RATE's Printing line: the page shows `Unit price: 0.085`, the text the server sent (no money work in the page), and no precision issue."""
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    token = "receipt-engine-sc155"
    with served(tmp_path, token) as (manager, base), playwright.sync_playwright() as driver:
        manager.configure(str(tmp_path / "managed"))
        run = read_file(manager, local_model, rf.FIXTURES["INV-RATE"](), "rate.pdf", InvoiceRun)
        run.stub([*wrong_lines(run), run.entry("Printing", "Printing", "11.20", quantity="100", unit_price="0.10")])
        run.extract()
        printing = next(item for item in run.record["items"] if item["description"] == "Printing")
        assert printing["display"]["unit_price_minor"] == "0.085"
        browser, page, failures = open_document(driver, base, token, run.doc, expect, "Printing")
        row = page.locator("#doc2-panel-record tr", has_text="Printing")
        expect(row).to_contain_text("Quantity: 120 · Unit price: 0.085")
        expect(page.locator("#doc2-panel-record")).not_to_contain_text("more precision than")
        assert failures == [], failures
        browser.close()


@browser_test
def test_sc158_step5_find_lights_the_lines_of_a_row_a_tax_line_and_the_total(tmp_path, local_model):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    token = "receipt-engine-sc158"
    with served(tmp_path, token) as (manager, base), playwright.sync_playwright() as driver:
        manager.configure(str(tmp_path / "managed"))
        dine = dine_run(manager, local_model)
        groc = read_file(manager, local_model, rf.FIXTURES["RC-GROC"](), "groc.pdf", ReceiptRun)
        groc_stub(groc)
        groc.extract()
        # A native PDF's evidence lights the printed words in the Image tab's overlay (trace.js `highlight`).
        lit = lambda page: page.locator("#doc2-viewer .sv-overlay polygon.selected title")
        browser, page, failures = open_document(driver, base, token, dine.doc, expect, "Burger")
        page.locator(".ledger-rows tbody tr", has_text="Burger").get_by_role("button", name="Find this row in the transcription").click()
        # Both of Burger's lines (`Burger 14.50`, `No onions`) are lit, and no other row's.
        expect(lit(page)).to_have_text(["Burger", "14.50", "No", "onions"], timeout=15000)
        # The B tax line lights its printed lines with 1.73, not the T line's 1.01 or the tender line's $46.19 alone.
        page.goto(f"{base}/#/documents/{groc.doc['id']}")
        page.reload()
        page.wait_for_load_state("networkidle")
        expect(page.locator("#doc2-panel-record")).to_contain_text("SYNTH MART", timeout=15000)
        page.locator(".ledger-rows tfoot").get_by_role("button", name="Find B tax line", exact=True).click()
        expect(lit(page).filter(has_text="1.73")).to_have_count(1, timeout=15000)
        expect(lit(page).filter(has_text="1.01")).to_have_count(0)
        # The total lights the TOTAL line's 61.92 and no other word (not the tender line's).
        page.get_by_role("button", name="Find total in the source").click()
        expect(lit(page)).to_have_text(["61.92"], timeout=15000)
        assert failures == [], failures
        browser.close()


@browser_test
def test_the_engines_notes_show_under_a_receipts_fields_as_a_bills_do(tmp_path, local_model):
    """FR-160 (a total the model listed, a row it missed), FR-155 (an unplaced line) and FR-163 (line totals worked out): each note the server stored is listed, in
    order, in the page's notes list; a receipt with no note has none."""
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    token = "receipt-engine-notes"
    with served(tmp_path, token) as (manager, base), playwright.sync_playwright() as driver:
        manager.configure(str(tmp_path / "managed"))
        online = read_file(manager, local_model, rf.FIXTURES["RC-ONLINE"](), "online.pdf", ReceiptRun)
        wrong = rf.STUB_ONLINE_WRONG
        items = [online.item("USB-C Cable 2m", "USB-C Cable 2m", wrong["amounts"][0], quantity="3", unit_price="8.99", taxed=True),
                 online.item("Desk Lamp", "Desk Lamp", wrong["amounts"][2], taxed=True), online.item("Subtotal", "Subtotal", "80.96")]
        summary = {"subtotal": online.value("80.96", "Subtotal"), "total": online.value("84.05", "Order Total"), "tax": online.value("5.10", "Tax")}
        online.stub("general", "SYNTH SHOP ONLINE", items, summary, final=4, category="electronics")
        online.extract()
        stray = read_file(manager, local_model, rf.FIXTURES["GROC-STRAY"](), "stray.pdf", ReceiptRun)
        groc_stub(stray, "GROC-STRAY")
        stray.extract()
        qty = read_file(manager, local_model, rf.FIXTURES["ONLINE-QTY"](), "qty.pdf", ReceiptRun)
        online_stub(qty)
        qty.extract()
        clean = read_file(manager, local_model, rf.FIXTURES["RC-GROC"](), "clean.pdf", ReceiptRun)
        groc_stub(clean)
        clean.extract()
        assert clean.notes == [] and any("Wireless Mouse" in note for note in online.notes) and any("Bottle return slip" in note for note in stray.notes)
        assert [note for note in qty.notes if note in WORKED] == WORKED
        for run, merchant in ((online, "SYNTH SHOP ONLINE"), (stray, "SYNTH MART"), (qty, "SYNTH SHOP ONLINE")):
            browser, page, failures = open_document(driver, base, token, run.doc, expect, merchant)
            notes = page.locator(NOTES)
            expect(notes).to_have_attribute("aria-label", "Notes from the reading")
            expect(notes.locator("li")).to_have_text(run.notes)
            assert failures == [], failures
            browser.close()
        browser, page, failures = open_document(driver, base, token, clean.doc, expect, "SYNTH MART")
        expect(page.locator(NOTES)).to_have_count(0)
        assert failures == [], failures
        browser.close()
