"""The browser steps of specs/pdf-table-engine-table-finder (test-contract.md): SC-194 steps 3 – 7 (the document page's Tables tab shows the engines' tables, with their
roles, guesses and find-cells), SC-195 steps 1 – 3 (a page no engine reads shows the one message, and the confirmation trade's line still lights its words) and SC-196
step 5 (Find from a record saved by the previous version lights the words it lit before). Opt-in (RUN_BROWSER_TESTS=1), synthetic data only, following
tests/test_paystub_engine_browser.py: each document is captured, read and extracted in the served library through the real services with the local model stub.

`TABLE_FINDER_SHOTS=<folder>` makes the tests save before / after screenshots of a bill's, a statement's and CF-GRID's Tables tab at 1440 and 390, light and dark
(`.claude/skills/ui-redesign/scripts/ui_shots.py` seeds its own household and cannot open a document's Tables tab, so the screenshots come from here).
"""
import json
import os
from pathlib import Path
import re

import pytest

from home_manager.core.jobs import Work
from home_manager.documents import extraction
from home_manager.documents.extraction import ExtractionService
from home_manager.documents.reasoning import ReasoningConfig
import investment_engine_fixtures as investment_fx
from model_server import vision_answer
import receipt_engine_fixtures as rf
import statement_account_fixtures as sf
from table_finder_baseline import ids_in
import table_finder_fixtures as tff
from test_bill_engine_record import util as bill_util
from test_investment_engine_record import started as investment_started
from test_paystub_engine_record import started
from test_receipt_engine_record import online_stub, started_as
from test_statement_accounts_browser import open_page, sql
from test_statement_rebuild import Recorded, s_replies
from test_taxes_v2_browser import served

browser_test = pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in local browser test")
BASELINE = Path(__file__).resolve().parent / "table_finder_data" / "baseline.json"
SHOTS = os.environ.get("TABLE_FINDER_SHOTS")
NO_TABLE = "No table was read from the printed columns on this page. The extracted text is available in Text."
AMOUNT = re.compile(r"^-?[\d,]+\.\d\d$")


def watch(page, base):
    """Page errors, Content Security Policy violations and every request that isn't to the app itself."""
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.on("console", lambda message: failures.append(message.text) if "Content Security Policy" in message.text else None)
    page.on("request", lambda request: failures.append(f"outside request: {request.url}") if not request.url.startswith((base, "blob:", "data:")) else None)
    return failures


def open_tables(page, expect, doc_id, base):
    page.goto(f"{base}/#/documents/{doc_id}")
    page.reload()  # The same route is not drawn again by a goto, and the run behind the page may have changed.
    page.wait_for_load_state("networkidle")
    page.wait_for_selector("#doc2-panel:not([hidden]) #doc2-steps li")
    viewer = page.locator("#doc2-viewer")
    viewer.get_by_role("tab", name="Tables", exact=True).click()
    panel = viewer.locator(".sv-tables")
    expect(panel).to_be_visible()
    return viewer, panel


def shoot(page, name):
    """The before / after screenshots (only when TABLE_FINDER_SHOTS names a folder): 1440 and 390, light and dark, the page's Tables tab as drawn."""
    if not SHOTS:
        return
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    keep = page.viewport_size
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        for width in (1440, 390):
            page.set_viewport_size({"width": width, "height": 1000})
            page.wait_for_timeout(300)
            page.screenshot(path=str(Path(SHOTS) / f"{name}-{width}-{scheme}.png"), full_page=True)
    page.emulate_media(color_scheme="light")
    page.set_viewport_size(keep)


def extract_with(run, replies, lines):
    """Extract a Run's document with `replies` (a function of the reading's lines): the saved run."""
    run.local_model["by_schema"] = replies(lines)
    config = ReasoningConfig(base_url=run.local_model["config"].base_url, model="synthetic-reasoning")
    service = ExtractionService(run.store, run.service)
    run_id, _ = service.enqueue(run.doc["id"], run.parse_id, config, home_currency="USD")
    service.run(run_id, Work.detached())
    saved = service.get(run_id)
    assert saved["status"] == "succeeded", saved["error"]
    return saved


def library(manager, model):
    """BL-UTIL, RC-ONLINE, IN-BROK and S (a bill, a receipt, an investment statement and a bank statement), each recorded by the new code: {name: (document, the run's result)}."""
    store = manager.store
    pdf_store = (store.library.inbox, store)
    found = {}
    bill = bill_util(pdf_store, model, name="bl-util.pdf")
    found["BL-UTIL"] = (bill.doc, bill.run["result"])
    receipt = started_as(started(pdf_store, model, rf.FIXTURES["RC-ONLINE"](), name="rc-online.pdf"))
    online_stub(receipt)
    receipt.extract()
    found["RC-ONLINE"] = (receipt.doc, receipt.run["result"])
    investment = investment_started(pdf_store, model, investment_fx.FIXTURES["IN-BROK"](), name="in-brok.pdf")
    investment.stub(investment_fx.STUB_BROK, ending="18,000.00")
    investment.extract()
    found["IN-BROK"] = (investment.doc, investment.run["result"])
    statement = started(pdf_store, model, sf.s_pages(), name="s.pdf")
    recorded = Recorded(store, statement.service, statement.doc, statement.parse_id, sf.reading_lines(statement.evidence), model)
    recorded.run(s_replies())
    found["S"] = (statement.doc, recorded.extraction["result"])
    return found


def page_tables(result):
    """The saved result's engine tables for page 1 as the JSON gives them (`roles` keys are strings)."""
    tables = json.loads(json.dumps(result["engine_tables"]))
    assert tables and {table["page"] for table in tables} == {1}
    return tables


def assert_engine_tables_drawn(page, expect, viewer, panel, tables):
    """SC-194 steps 3 – 5 for one document: captions, `data-role`, guesses, find-cells and the first amount cell's words."""
    grids = panel.locator("table.sv-table")
    expect(grids).to_have_count(len(tables))
    captions = grids.locator("caption").all_text_contents()
    assert captions == [f"Page 1 · Table {number} · Read from the printed columns" for number in range(1, len(tables) + 1)], captions
    assert not [caption for caption in captions if "From PDF text positions" in caption]
    for number, table in enumerate(tables):
        grid = grids.nth(number)
        assert grid.get_attribute("data-table-id") == table["id"]
        header = table["header_rows"][0]["cells"]
        roles = grid.locator("thead tr").first.locator("th").evaluate_all("cells => cells.map(cell => cell.dataset.role || null)")
        assert roles[:len(header)] == [table["roles"].get(str(position)) for position in range(len(header))], (roles, table["roles"])
        assert roles[len(header):] == [None]  # The Source column.
        assert grid.locator("tbody tr").count() == len(table["rows"])
    guesses = [text for table in tables for text in table["guesses"]]
    expect(panel.locator(".sv-guesses li")).to_have_count(len(guesses))
    assert panel.locator(".sv-guesses li").all_text_contents() == guesses
    # Step 5: every non-blank cell is a button named for its quote.
    drawn = panel.locator("[data-cell-id]").evaluate_all(
        "cells => cells.map(cell => { const find = cell.querySelector('button'); return [find ? find.textContent : cell.textContent, find ? find.getAttribute('aria-label') : null]; })")
    served_quotes = [cell["quote"] for table in tables for row in [*table["header_rows"], *table["rows"]] for cell in row["cells"]]
    assert len(drawn) == len(served_quotes)
    for (shown, label), quote in zip(drawn, served_quotes):
        if quote:
            assert label == f"Show {quote} on PDF page 1" and shown == quote, (shown, label, quote)
        else:
            assert label is None
    first = next(cell for table in tables for row in table["rows"][:1] for cell in row["cells"][1:] if AMOUNT.match(cell["quote"]))
    panel.get_by_role("button", name=f"Show {first['quote']} on PDF page 1").first.click()
    selected = viewer.locator(".sv-overlay polygon.selected")
    expect(selected).to_have_count(len(first["word_ids"]), timeout=15000)
    assert sorted(viewer.locator(".sv-overlay polygon.selected title").all_text_contents()) == sorted(first["quote"].split(" "))


@browser_test
def test_sc194_the_tables_tab_shows_the_engines_tables_with_their_roles_guesses_and_find_cells(tmp_path, local_model):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    token = "table-finder-sc194"
    with served(tmp_path, token) as (manager, base), playwright.sync_playwright() as driver:
        manager.configure(str(tmp_path / "managed"))
        found = library(manager, local_model)
        # Step 7's page: a scanned PDF page whose transcription holds a table (read only; no engine reads it).
        scanned_pdf = started_scanned(manager, local_model)
        browser, page, _ = open_page(driver, base, token, f"documents/{found['S'][0]['id']}")
        failures = watch(page, base)
        for name, label in (("BL-UTIL", "bill"), ("S", "statement")):  # Saved first, so a failed assertion below still leaves the images.
            open_tables(page, expect, found[name][0]["id"], base)
            shoot(page, f"{label}-tables")
        for doc, result in found.values():
            viewer, panel = open_tables(page, expect, doc["id"], base)
            assert_engine_tables_drawn(page, expect, viewer, panel, page_tables(result))
        viewer, panel = open_tables(page, expect, scanned_pdf["id"], base)
        expect(panel.locator("table.sv-table")).to_have_count(1)
        expect(panel.locator("table.sv-table caption")).to_have_text("Page 1 · Table 1 · Reported by vision")
        assert panel.locator("table.sv-table").get_attribute("data-table-id")
        assert failures == [], failures
        browser.close()


def started_scanned(manager, model):
    """A one-page scanned PDF (image only) whose vision stub transcribes a table: read, never extracted."""
    from conftest import inbox_scan
    from home_manager.documents.receipt_service import ReceiptService
    from test_pdf import make_pdf
    store = manager.store
    make_pdf(store.library.inbox / "scan.pdf", [None])
    inbox_scan(store)
    doc = next(item for item in store.documents()["items"] if item["relative_path"].endswith("scan.pdf"))
    model["output"] = vision_answer("Description  Current  YTD\nBonus  100.00  500.00", tables=[
        {"header_rows": [{"line_index": 0, "cells": ["Description", "Current", "YTD"]}], "rows": [{"line_index": 1, "cells": ["Bonus", "100.00", "500.00"]}]}])
    service = ReceiptService(store)
    parse_id, _ = service.enqueue(doc["id"], vision=model["config"])
    service.run(parse_id, Work.detached())
    assert service.get(parse_id)["status"] == "succeeded", service.get(parse_id)["error"]
    assert [page["method"] for page in service.get(parse_id)["result"]["pages"]] == ["vision_model"]
    return doc


def cf_grid(manager, model):
    """CF-GRID captured and read by the real reader (a native text page, one printed grid), not yet extracted: (the Run, the reading's lines)."""
    store = manager.store
    run = started((store.library.inbox, store), model, tff.cf_grid_pages(), name="cf-grid.pdf")
    tff.pcheck_cf_grid(run.evidence)
    return run, sf.reading_lines(run.evidence)


@browser_test
def test_sc195_a_page_no_engine_reads_shows_the_one_message_and_the_trades_line_still_lights_its_words(tmp_path, local_model):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    token = "table-finder-sc195"
    with served(tmp_path, token) as (manager, base), playwright.sync_playwright() as driver:
        manager.configure(str(tmp_path / "managed"))
        run, lines = cf_grid(manager, local_model)
        browser, page, _ = open_page(driver, base, token, f"documents/{run.doc['id']}")
        failures = watch(page, base)
        # Step 3: before extraction (only the reading run) the Tables tab already shows the message; step 1: recorded, the same.
        viewer, panel = open_tables(page, expect, run.doc["id"], base)
        shoot(page, "cf-grid-tables-read")
        read_text = panel.inner_text().strip()
        read_tables = panel.locator("table.sv-table").count()
        saved = extract_with(run, tff.stub_cf_grid, lines)
        viewer, panel = open_tables(page, expect, run.doc["id"], base)
        shoot(page, "cf-grid-tables")
        for tables, text in ((read_tables, read_text), (panel.locator("table.sv-table").count(), panel.inner_text().strip())):
            assert (tables, text) == (0, NO_TABLE)
        assert saved["result"]["engine_tables"] == []
        # Step 2: the trade's saved locator names the grid row's line, and that id resolves through the saved layout to the row's ten words.
        trades = saved["result"]["normalized"]["trades"]
        assert [trade["locator"]["line_ids"] for trade in trades] == [[line] for line in tff.EXP_CF_GRID_LINES]
        words = {word["id"]: word["text"] for word in run.service.get(run.parse_id)["result"]["pages"][0]["layout"]["words"]}
        layout = run.service.get(run.parse_id)["result"]["pages"][0]["layout"]
        [grid] = layout["tables"]
        cells = sorted([cell for cell in grid["cells"] if cell["row"] == 1], key=lambda cell: cell["column"])
        row_words = [words[word] for cell in cells for word in cell["word_ids"]]
        assert row_words == ["Buy", "SYNTH", "TOTAL", "MARKET", "ETF", "SYMX", "10", "250.00", "4.95", "2,504.95"]
        page.evaluate("id => doc2.viewer.highlight([id])", tff.EXP_CF_GRID_LINES[0])
        selected = viewer.locator(".sv-overlay polygon.selected")
        expect(selected).to_have_count(10, timeout=15000)
        assert sorted(viewer.locator(".sv-overlay polygon.selected title").all_text_contents()) == sorted(row_words)
        # Step 2 through the control the user presses (G6, SL-06): each trade on the Record tab has one Find; trade 1's lights the row's ten words.
        words_of_row = lambda number: [words[word] for cell in sorted([cell for cell in grid["cells"] if cell["row"] == number], key=lambda cell: cell["column"]) for word in cell["word_ids"]]
        page.set_viewport_size({"width": 1366, "height": 768})
        page.goto(f"{base}/#/documents/{run.doc['id']}")
        page.reload()
        page.wait_for_load_state("networkidle")
        record = page.locator("#doc2-panel-record")
        facts = record.locator("dl.detail-list")
        expect(facts).to_be_visible(timeout=15000)
        shoot(page, "cf-grid-record")
        names = [trade["name"] for trade in trades]
        expect(facts.locator("dd:has(button.link-button[data-trade])")).to_have_count(2)
        for number, name in enumerate(names, 1):
            find = facts.locator(f"dd button.link-button[data-trade='{number}']")
            expect(find).to_have_count(1)
            expect(find).to_have_text("Find")
            expect(find).to_have_attribute("aria-label", f"Find trade {number} ({name}) in the source")
            assert find.evaluate("button => button.parentElement.tagName === 'DD' && button.previousSibling.nodeType === Node.TEXT_NODE")  # After its trade's text, in its dd.
        # The decision stays in view at 1366×768, with the Find links added (Layout rule 1), and nothing scrolls sideways.
        confirm = page.locator("#doc2-decision").get_by_role("button", name="Confirm", exact=True)
        expect(confirm).to_be_visible()
        box = confirm.bounding_box()
        assert box["y"] >= 0 and box["y"] + box["height"] <= 768, box
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        facts.locator("dd button[data-trade='1']").click()
        selected = viewer.locator(".sv-overlay polygon.selected")
        expect(selected).to_have_count(10, timeout=15000)
        assert sorted(viewer.locator(".sv-overlay polygon.selected title").all_text_contents()) == sorted(["Buy", "SYNTH", "TOTAL", "MARKET", "ETF", "SYMX", "10", "250.00", "4.95", "2,504.95"])
        facts.locator("dd button[data-trade='2']").click()
        second = words_of_row(2)
        expect(selected).to_have_count(len(second), timeout=15000)
        assert sorted(viewer.locator(".sv-overlay polygon.selected title").all_text_contents()) == sorted(second) and second != row_words
        # Keyboard: Find 1 comes before Find 2 in the page's order, nothing focusable sits between them, and the focus ring shows.
        facts.locator("dd button[data-trade='1']").focus()
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.dataset.trade") == "2"
        assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle") == "solid"
        assert facts.locator("dd button[data-trade='1']").evaluate("first => !!(first.compareDocumentPosition(document.querySelector(\"dd button[data-trade='2']\")) & Node.DOCUMENT_POSITION_FOLLOWING)")
        # A narrow screen: Find wraps with its trade, and the page doesn't scroll sideways (390).
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(300)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        expect(facts.locator("dd button[data-trade='2']")).to_be_visible()
        assert failures == [], failures
        browser.close()


OLD_VERSION = "typed-extraction-v60-investment-engine"


@browser_test
def test_sc196_step_5_find_from_a_record_saved_by_the_previous_version_lights_the_words_it_lit_before(tmp_path, local_model, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    token = "table-finder-sc196"
    ch7 = json.loads(BASELINE.read_text(encoding="utf-8"))["ch7"]["S"]
    with served(tmp_path, token) as (manager, base), playwright.sync_playwright() as driver:
        manager.configure(str(tmp_path / "managed"))
        monkeypatch.setattr(extraction, "EXTRACTION_VERSION", OLD_VERSION)  # The seed is the previous version's record.
        store = manager.store
        statement = started((store.library.inbox, store), local_model, sf.s_pages(), name="s.pdf")
        recorded = Recorded(store, statement.service, statement.doc, statement.parse_id, sf.reading_lines(statement.evidence), local_model)
        recorded.run(s_replies())
        assert recorded.extraction["prompt_version"] == OLD_VERSION
        [(locator,)] = sql(manager, "SELECT e.locator_json FROM transactions t JOIN financial_evidence_links e ON e.record_type='transaction' AND e.record_id=t.id "
                                    "WHERE t.amount_minor=2")  # s2 (0.02).
        located = json.loads(locator)
        expected = {word for name in ids_in(located) if ch7["ids"].get(name) for word in ch7["ids"][name]}
        assert expected and set(ch7["ids"]) >= {name for name in ids_in(located) if name.startswith("page-1-layout")}
        words = {word["id"]: word["text"] for word in statement.service.get(statement.parse_id)["result"]["pages"][0]["layout"]["words"]}
        browser, page, failures = open_page(driver, base, token, f"documents/{statement.doc['id']}")
        record = page.locator("#doc2-panel-record")
        expect(record).to_contain_text("SYNTH BANK", timeout=15000)
        row = record.locator("tbody tr", has=page.locator("td.numeric", has_text="0.02"))
        expect(row).to_have_count(1)
        row.get_by_role("button", name="Find this row in the transcription").click()
        viewer = page.locator("#doc2-viewer")
        expect(viewer.locator(".sv-overlay polygon.selected").first).to_be_attached(timeout=15000)
        lit = viewer.locator(".sv-overlay polygon.selected title").all_text_contents()
        assert sorted(lit) == sorted(words[word] for word in expected), lit
        assert not failures, failures
        browser.close()
