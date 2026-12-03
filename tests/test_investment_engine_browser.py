"""The browser steps of the investment holdings engine (specs/pdf-table-engine-investments/test-contract.md), slice SL-07: SC-176 step 5 (the Investments page shows
SYBX's printed price `23.4567`, the server's text, while an ordinary price keeps its money cell), SC-181 step 3 (Find on SYBX lights both lines and `3,573.56`; Find on the
ending value lights the cited `18,000.00` and nothing else) and the engine's notes (FR-185, FR-186) shown on the document page's investment record in the same
`.doc2-notes` list the other kinds use. Opt-in (RUN_BROWSER_TESTS=1), synthetic data only, following tests/test_receipt_engine_browser.py: the file is captured, read and
extracted in the served library through the real services with the contract's `local_model` doubles. The server's side of each step is asserted in
tests/test_investment_engine_record.py.
"""
import os

import pytest

import investment_engine_fixtures as fx
from test_bill_engine_browser import open_document, read_file
from test_investment_engine_record import ADMIRAL, Inv
from test_taxes_v2_browser import served

browser_test = pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in local browser test")
RECORD = "#doc2-panel-record"
LIT = "#doc2-viewer .sv-overlay polygon.selected title"


def wrap_run(manager, local_model):
    """IN-BROK-WRAP recorded with the stub that lists the wrapped name's second line too (SYBX's joined line)."""
    run = read_file(manager, local_model, fx.FIXTURES["IN-BROK-WRAP"](), "wrap.pdf", Inv)
    run.stub([*fx.STUB_BROK[:2], ADMIRAL, *fx.STUB_BROK[2:]], ending="18,000.00")
    run.extract()
    return run


@browser_test
def test_sc176_step5_the_investments_page_shows_the_printed_price_the_server_sent(tmp_path, local_model):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    token = "investment-engine-sc176"
    with served(tmp_path, token) as (manager, base), playwright.sync_playwright() as driver:
        manager.configure(str(tmp_path / "managed"))
        run = wrap_run(manager, local_model)
        browser, page, failures = open_document(driver, base, token, run.doc, expect, "SYNTH BROKERAGE")
        page.goto(f"{base}/#/investments?account={run.account_id}&tab=holdings")
        table = page.locator("#inv2-holdings-panel table")
        expect(table).to_be_visible(timeout=15000)
        bond = table.locator("tbody tr", has_text="SYNTH BOND INDEX FUND")
        expect(bond).to_contain_text("23.4567")  # The server's text, not 23.46 worked out in the page.
        expect(bond).not_to_contain_text("23.46")
        # A price with no printed text keeps today's money cell.
        expect(table.locator("tbody tr", has_text="SYNTH TOTAL MARKET ETF")).to_contain_text("250.00")
        assert failures == [], failures
        browser.close()


@browser_test
def test_sc181_step3_find_lights_the_holdings_lines_and_the_ending_value(tmp_path, local_model):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    token = "investment-engine-sc181"
    with served(tmp_path, token) as (manager, base), playwright.sync_playwright() as driver:
        manager.configure(str(tmp_path / "managed"))
        run = wrap_run(manager, local_model)
        browser, page, failures = open_document(driver, base, token, run.doc, expect, "SYNTH BROKERAGE")
        record = page.locator(RECORD)
        expect(record.locator("tbody tr")).to_have_count(4, timeout=15000)  # Each holding the statement listed.
        # Find on SYBX lights both its lines (the row and the wrapped name) and its printed 3,573.56.
        record.get_by_role("button", name="Find SYNTH BOND INDEX FUND in the source").click()
        expect(page.locator(LIT).filter(has_text="3,573.56")).to_have_count(1, timeout=15000)
        expect(page.locator(LIT).filter(has_text="ADMIRAL")).to_have_count(1)
        expect(page.locator(LIT).filter(has_text="SYNTH")).not_to_have_count(0)
        # No other holding's value is lit.
        expect(page.locator(LIT).filter(has_text="3,002.50")).to_have_count(0)
        expect(page.locator(LIT).filter(has_text="10,000.00")).to_have_count(0)
        # Find on the ending value lights the cited 18,000.00 and no other word.
        record.get_by_role("button", name="Find value in the source").click()
        expect(page.locator(LIT)).to_have_text(["18,000.00"], timeout=15000)
        assert failures == [], failures
        browser.close()


@browser_test
def test_the_engines_notes_show_on_the_investment_record(tmp_path, local_model):
    """FR-185 / FR-186: the note the server stored for the wrapped name's second line is listed, in the page's notes list; a statement with no note has none."""
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    token = "investment-engine-notes"
    with served(tmp_path, token) as (manager, base), playwright.sync_playwright() as driver:
        manager.configure(str(tmp_path / "managed"))
        run = wrap_run(manager, local_model)
        assert run.notes and any("ADMIRAL SHARES" in note for note in run.notes)
        browser, page, failures = open_document(driver, base, token, run.doc, expect, "SYNTH BROKERAGE")
        notes = page.locator(f"{RECORD} .doc2-notes")
        expect(notes).to_have_attribute("aria-label", "Notes from the reading")
        expect(notes.locator("li")).to_have_text(run.notes)
        # The printed price is the Investments page's alone: the document page's holdings list shows names and values.
        expect(page.locator(RECORD)).not_to_contain_text("23.4567")
        assert failures == [], failures
        browser.close()
        clean = read_file(manager, local_model, fx.FIXTURES["IN-BROK"](), "clean.pdf", Inv)
        clean.stub()
        clean.extract()
        assert clean.notes == []
        browser, page, failures = open_document(driver, base, token, clean.doc, expect, "SYNTH BROKERAGE")
        expect(page.locator(f"{RECORD} .doc2-notes")).to_have_count(0)
        assert failures == [], failures
        browser.close()
