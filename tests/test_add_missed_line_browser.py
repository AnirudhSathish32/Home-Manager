"""Add a line the model missed, on the document page, in a real browser (specs/add-missed-line: FR-01, FR-02 and FR-05 on the page;
SC-01, SC-02, SC-04, SC-05, SC-06 and SC-08).

The records are drawn and read by the fake models (tests/donation_fixtures.py, tests/seed_documents.py: synthetic data only). The page is
driven as a person would; every end state is read back with SQL, never through the page."""
import json
import re
import socket
import threading
import time

import pytest
import uvicorn

from donation_fixtures import confirm, record_paystub, record_receipt
from home_manager.app.api import create_app
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.finance.ledger import HouseholdConfig
from home_manager.library.scanner import ScanLimits
from model_server import vision_answer
from seed_documents import document_server, seed_bill
from test_document_v2_browser import NO_OVERFLOW, open_document, watch_errors
from test_receipt_segments import LINES, split_answers
from test_receipts import make_receipt
from test_ui_parity import browser_test

TOKEN = "add-missed-line-browser-test"
CORRECT = {"name": "Correct…", "exact": True}


def seed(manager, model):
    """A receipt missing its 0.50 line (waiting for review), a confirmed one, a rejected one, one with an earlier version, a phone bill and a
    confirmed pay stub (its Regular pay and Federal tax lines read)."""
    ids = {}
    missing = record_receipt(manager, model, name="missing-cafe.png", merchant="MISSING CAFE", items=(("LATTE", "3.50"), ("LATTE", "3.50")),
                             subtotal="7.50", tax="0.60", total="8.10")
    assert manager.ledger.record("receipt", missing["record_id"])["review_status"] == "needs_review"
    ids.update(missing_doc=missing["doc_id"], missing_record=missing["record_id"], missing_outputs=missing["outputs"], model=model)  # The model server's state, to read again
    sure = record_receipt(manager, model, name="confirmed-deli.png", merchant="CONFIRMED DELI")
    confirm(manager, "receipt", sure["record_id"])
    ids.update(sure_doc=sure["doc_id"], sure_record=sure["record_id"])
    rejected = record_receipt(manager, model, name="rejected-diner.png", merchant="REJECTED DINER")
    manager.ledger.review("receipt", rejected["record_id"], "rejected")
    ids.update(rejected_doc=rejected["doc_id"], rejected_record=rejected["record_id"])
    old = record_receipt(manager, model, name="old-deli.png", merchant="OLD DELI", rewritten=True)
    with manager.store.connection() as db:
        first = db.execute("SELECT blob_hash FROM receipts WHERE id=?", (old["record_id"],)).fetchone()[0]
    ids.update(old_doc=old["doc_id"], old_hash=first, old_record=old["record_id"])
    bill = seed_bill(manager, model)
    ids.update(bill_doc=bill["doc_id"], bill_record=bill["record_id"])
    stub = record_paystub(manager, model, tax_line=True, name="confirmed-stub.png")
    confirm(manager, "income_record", stub["record_id"])
    ids.update(sure_stub_doc=stub["doc_id"], sure_stub_record=stub["record_id"])
    return ids


def added(manager, table, record_id):
    """The lines you added to a record, by position: [(description, amount in minor units)]."""
    column, amount = ("receipt_id", "line_total_minor") if table == "receipt_items" else ("income_record_id", "current_minor")
    with manager.store.connection() as db:
        return [tuple(row) for row in db.execute(f"SELECT description,{amount} FROM {table} WHERE {column}=? AND added_key IS NOT NULL ORDER BY position", (record_id,))]


def chain(manager, record_type, record_id):
    with manager.store.connection() as db:
        return [dict(row) for row in db.execute("SELECT field,previous,value,reason FROM record_corrections WHERE record_type=? AND record_id=? "
                                                "AND field LIKE 'added_line:%' ORDER BY id", (record_type, record_id))]


def open_form(page, expect):
    """Add a line, with the record's Correct… open where the record needs it. Returns the form."""
    correct = page.locator("#doc2-decision").get_by_role("button", **CORRECT)
    if correct.get_attribute("aria-expanded") != "true":
        correct.click()
    page.locator("#doc2-add-line").click()
    form = page.locator("#doc2-add-line-form")
    expect(form).to_be_visible()
    return form


def add_receipt_line(page, expect, description="Bag fee", price="0.50", code=None):
    form = open_form(page, expect)
    form.get_by_label("Item").fill(description)
    if code:
        form.get_by_label("Code", exact=True).fill(code)
    form.get_by_label("Line total").fill(price)
    form.get_by_role("button", name="Save").click()
    expect(page.locator("tr[data-added]", has_text=description)).to_be_visible()
    if code:
        expect(page.locator("tr[data-added]", has_text=description).locator("td[data-col=code]")).to_have_text(code)


def confirm_dialog(page, expect, accept):
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    dialog.locator("#confirm-accept" if accept else "#confirm-cancel").click()
    expect(dialog).to_be_hidden()


@browser_test
def test_sc02_sc01_sc05_sc06_a_receipt_takes_a_line_keeps_it_when_read_again_and_changes_it_through_its_history(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        failures = watch_errors(page)
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        add, correct = page.locator("#doc2-add-line"), page.locator("#doc2-decision").get_by_role("button", **CORRECT)

        # SC-02: on a receipt you confirmed, Add a line waits for Correct…; the added row is marked and stored once.
        open_document(page, base, ids["sure_doc"])
        expect(add).to_be_hidden()
        correct.click()
        expect(add).to_be_visible()
        add_receipt_line(page, expect, code="0071057")
        row = page.locator("tr[data-added]")
        expect(row).to_have_count(1)
        expect(row).to_contain_text("Added by you")
        assert added(manager, "receipt_items", ids["sure_record"]) == [("Bag fee", 50)]
        expect(correct).to_have_attribute("aria-expanded", "true")  # The page drew again, and Correct… stays open for the next line.
        expect(add).to_be_visible()

        # A confirmed record's History Undo asks first; Cancel changes nothing, then it goes.
        page.locator("#doc2-tab-history").click()
        entry = page.locator("#doc2-history .history-row", has_text="Added line: Bag fee")
        expect(entry).to_contain_text("Bag fee · 0.50")
        entry.get_by_role("button", name="Undo").click()
        expect(page.get_by_role("dialog")).to_contain_text("This record is confirmed. Undo this change to its lines?")
        confirm_dialog(page, expect, accept=False)
        assert added(manager, "receipt_items", ids["sure_record"]) == [("Bag fee", 50)]
        entry.get_by_role("button", name="Undo").click()
        confirm_dialog(page, expect, accept=True)
        expect(page.locator("#doc2-history .history-row", has_text="Removed line: Bag fee")).to_have_count(1)
        assert added(manager, "receipt_items", ids["sure_record"]) == []

        # SC-01: the receipt missing a line. Add a line → the marked row; the History tab lists it.
        open_document(page, base, ids["missing_doc"])
        expect(add).to_be_hidden()
        add_receipt_line(page, expect)
        assert added(manager, "receipt_items", ids["missing_record"]) == [("Bag fee", 50)]
        page.locator("#doc2-tab-history").click()
        expect(page.locator("#doc2-history")).to_contain_text("Added line: Bag fee")

        # Read again with the same stubbed answers: the line is there once, after the read lines.
        run = manager.receipts.history(ids["missing_doc"])[0]["id"]
        ids["model"]["outputs"] = ids["missing_outputs"]
        manager.start_extraction(ids["missing_doc"], run, force=True)
        manager.future.result(timeout=60)
        open_document(page, base, ids["missing_doc"])
        expect(page.locator("tr[data-added]")).to_have_count(1)
        expect(page.locator("tr[data-added]")).to_contain_text("Bag fee")
        assert added(manager, "receipt_items", ids["missing_record"]) == [("Bag fee", 50)]
        assert len(chain(manager, "receipt", ids["missing_record"])) == 1  # A reading writes no chain row.

        # SC-05: its price corrected from its row's Correct, then Delete (asks; Cancel keeps it).
        if correct.get_attribute("aria-expanded") != "true":  # Still open from the add above.
            correct.click()
        page.get_by_role("button", name="Correct Bag fee").click()
        page.locator(".doc2-row-form").get_by_label("Line total").fill("0.75")
        page.locator(".doc2-row-form").get_by_role("button", name="Save").click()
        expect(page.locator("tr[data-added]")).to_contain_text("0.75")
        assert added(manager, "receipt_items", ids["missing_record"]) == [("Bag fee", 75)]
        correct.click()
        page.get_by_role("button", name="Delete Bag fee").click()
        confirm_dialog(page, expect, accept=False)
        expect(page.locator("tr[data-added]")).to_have_count(1)
        page.get_by_role("button", name="Delete Bag fee").click()
        confirm_dialog(page, expect, accept=True)
        expect(page.locator("tr[data-added]")).to_have_count(0)
        assert added(manager, "receipt_items", ids["missing_record"]) == []
        page.locator("#doc2-tab-history").click()
        expect(page.locator("#doc2-history")).to_contain_text("Removed line: Bag fee")

        # History Undo of the removal puts the line back (the record isn't confirmed, so it doesn't ask).
        # An "Added line: Bag fee" row already exists from the first add, so wait for the history to gain the undo's own entry instead.
        history = page.locator("#doc2-history .history-row")
        before = history.count()
        page.locator("#doc2-history .history-row", has_text="Removed line: Bag fee").first.get_by_role("button", name="Undo").click()
        expect(history).to_have_count(before + 1)
        assert added(manager, "receipt_items", ids["missing_record"]) == [("Bag fee", 75)]

        # SC-06: nothing to add to on a rejected receipt or an earlier version.
        open_document(page, base, ids["rejected_doc"])
        expect(add).to_have_count(0)
        expect(page.locator("#doc2-add-line-form")).to_have_count(0)
        open_document(page, base, ids["old_doc"], f"?version={ids['old_hash']}")
        expect(page.locator("#doc2-version-banner")).to_contain_text("earlier preserved version")
        expect(add).to_be_hidden()
        assert failures == []
        browser.close()


@browser_test
def test_sc04_sc05_a_bill_and_a_pay_stub_take_a_line_and_a_pay_line_is_removed_after_asking(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, paystub=True, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        failures = watch_errors(page)
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        add = page.locator("#doc2-add-line")

        # SC-04: a bill line with a line holder.
        open_document(page, base, ids["bill_doc"])
        form = open_form(page, expect)
        form.get_by_label("Line", exact=True).fill("Water")
        form.get_by_label("Amount").fill("5.00")
        form.get_by_label("Line holder").fill("Alex 555-201-1111")
        form.get_by_role("button", name="Save").click()
        row = page.locator("tr[data-added]")
        expect(row).to_have_count(1)
        expect(row).to_contain_text("Added by you")
        expect(row).to_contain_text("Alex 555-201-1111")
        assert added(manager, "receipt_items", ids["bill_record"]) == [("Water", 500)]

        # SC-04: a pay stub line (Taxes, this period and year to date), shown without Correct… because the stub isn't confirmed.
        open_document(page, base, ids["paystub_doc"])
        expect(add).to_be_visible()
        add.click()
        form = page.locator("#doc2-add-line-form")
        form.get_by_label("Description").fill("Federal tax")
        form.get_by_label("Group").select_option("tax")
        form.get_by_label("This period").fill("12000.00")
        form.get_by_label("Year to date").fill("12000.00")
        form.get_by_role("button", name="Save").click()
        row = page.locator(".paystub-table tr[data-added]")
        expect(row).to_have_count(1)
        expect(row).to_contain_text("Added by you")
        expect(row).to_contain_text("Federal tax")
        assert added(manager, "income_lines", ids["paystub_record"]) == [("Federal tax", 1200000)]
        assert json.loads(chain(manager, "income_record", ids["paystub_record"])[0]["value"])["group"] == "tax"

        # SC-05: Remove asks first; Cancel keeps the line, and the read line has no Remove.
        expect(page.get_by_role("button", name="Remove Regular pay")).to_have_count(0)
        page.get_by_role("button", name="Remove Federal tax").click()
        confirm_dialog(page, expect, accept=False)
        expect(page.locator(".paystub-table tr[data-added]")).to_have_count(1)
        page.get_by_role("button", name="Remove Federal tax").click()
        confirm_dialog(page, expect, accept=True)
        expect(page.locator(".paystub-table tr[data-added]")).to_have_count(0)
        assert added(manager, "income_lines", ids["paystub_record"]) == []
        page.locator("#doc2-tab-history").click()
        expect(page.locator("#doc2-history")).to_contain_text("Removed line: Federal tax")

        # FR-01 on a confirmed pay stub: Add a line waits for Correct…, and a read pay line's open Correct form stays when Correct… closes.
        open_document(page, base, ids["sure_stub_doc"])
        expect(add).to_be_hidden()
        page.get_by_role("button", name="Correct Regular pay").click()
        correct = page.locator("#doc2-decision").get_by_role("button", **CORRECT)
        correct.click()
        expect(add).to_be_visible()
        add.click()
        expect(page.locator("#doc2-add-line-form")).to_be_visible()
        correct.click()
        expect(add).to_be_hidden()
        expect(page.locator("#doc2-add-line-form")).to_have_count(0)
        expect(page.get_by_role("button", name="Correct Regular pay")).to_have_attribute("aria-expanded", "true")
        expect(page.locator(".doc2-row-form")).to_have_count(1)
        assert failures == []
        browser.close()


@browser_test
def test_sc08_a_double_click_adds_one_line_a_refusal_keeps_the_form_and_the_page_fits(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        failures = watch_errors(page)
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        open_document(page, base, ids["missing_doc"])
        add = page.locator("#doc2-add-line")

        # A refusal (no description): the message shows in the form, which keeps its values.
        form = open_form(page, expect)
        form.get_by_label("Line total").fill("0.50")
        form.get_by_role("button", name="Save").click()
        expect(form.get_by_role("alert")).not_to_be_empty()
        expect(form).to_be_visible()
        expect(form.get_by_label("Line total")).to_have_value("0.50")
        assert added(manager, "receipt_items", ids["missing_record"]) == []

        # Esc closes the form and focuses Add a line.
        form.get_by_label("Item").focus()
        page.keyboard.press("Escape")
        expect(page.locator("#doc2-add-line-form")).to_have_count(0)
        expect(add).to_be_focused()

        # Confirm ends above 768 at 1366×768 with Correct… and the form open, and nothing scrolls sideways at three widths.
        form = open_form(page, expect)
        box = page.get_by_role("button", name="Confirm", exact=True).bounding_box()
        assert box["y"] + box["height"] <= 768
        for width in (390, 768, 1440):
            page.set_viewport_size({"width": width, "height": 800})
            expect(form).to_be_visible()
            assert page.evaluate(NO_OVERFLOW), width
        page.set_viewport_size({"width": 1366, "height": 768})

        # Save double-clicked: one row.
        form.get_by_label("Item").fill("Bag fee")
        form.get_by_label("Line total").fill("0.50")
        form.get_by_role("button", name="Save").dblclick()
        expect(page.locator("tr[data-added]")).to_have_count(1)
        assert added(manager, "receipt_items", ids["missing_record"]) == [("Bag fee", 50)]
        assert len(chain(manager, "receipt", ids["missing_record"])) == 1
        assert failures == []
        browser.close()


def test_correct_stays_open_after_an_add_so_the_next_missed_line_is_added_without_reopening_it(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        failures = watch_errors(page)
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        open_document(page, base, ids["sure_doc"])  # A confirmed receipt: Add a line is offered only while Correct… is open.
        correct, add = page.locator("#doc2-decision").get_by_role("button", **CORRECT), page.locator("#doc2-add-line")
        correct.click()
        add_receipt_line(page, expect, "Bag fee", "0.50")
        expect(correct).to_have_attribute("aria-expanded", "true")
        expect(add).to_be_visible()
        expect(add).to_be_focused()
        # The second line takes no Correct… click.
        form = page.locator("#doc2-add-line-form")
        add.click()
        expect(form).to_be_visible()
        form.get_by_label("Item").fill("Carrier bag")
        form.get_by_label("Line total").fill("0.25")
        form.get_by_role("button", name="Save").click()
        expect(page.locator("tr[data-added]", has_text="Carrier bag")).to_be_visible()
        rows = page.locator("tr[data-added]")
        expect(rows).to_have_count(2)
        for index in range(2):
            expect(rows.nth(index)).to_contain_text("Added by you")
        expect(correct).to_have_attribute("aria-expanded", "true")
        expect(add).to_be_visible()
        assert added(manager, "receipt_items", ids["sure_record"]) == [("Bag fee", 50), ("Carrier bag", 25)]
        assert len(chain(manager, "receipt", ids["sure_record"])) == 2
        # A record that was not in Correct… stays closed: closing it by hand keeps it closed.
        correct.click()
        expect(add).to_be_hidden()
        assert failures == []
        browser.close()


@browser_test
def test_r32_switching_records_while_the_refresh_after_an_add_is_pending_does_not_open_correct_on_the_other_record(tmp_path, local_model):
    """A file holding two receipts keeps one page state across a record switch. The refresh after an Add is held (route interception) while the
    other receipt is chosen; when it is released, the other receipt's Correct… stays closed and Add a line takes no focus. The line itself was
    saved on the first receipt."""
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    app = create_app(tmp_path / "control", TOKEN, port, ScanLimits(stability_seconds=0))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        manager = app.state.manager
        manager.configure(str(tmp_path / "managed"))
        make_receipt(manager.store.library.inbox / "pile.png")
        local_model["output"] = vision_answer("\n".join(LINES))
        manager.configure_vision(local_model["config"])
        manager.start_inbox()
        manager.future.result(timeout=30)
        manager.configure_reasoning(ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning"))
        manager.configure_household(HouseholdConfig(auto_identify_items=False))
        doc = manager.store.documents()["items"][0]
        local_model["outputs"] = split_answers()
        manager.start_extraction(doc["id"], manager.receipts.history(doc["id"])[0]["id"])
        manager.future.result(timeout=30)
        with manager.store.connection() as db:
            first = db.execute("SELECT id FROM receipts WHERE segment=0").fetchone()[0]
            other = db.execute("SELECT id FROM receipts WHERE segment=1").fetchone()[0]
        with playwright.sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            failures = watch_errors(page)
            held, holding = [], []
            document_refresh = re.compile(rf"/api/documents/{doc['id']}(\?.*)?$")

            def hold(route):
                held.append(route) if holding else route.continue_()
            page.route(document_refresh, hold)
            page.goto(f"http://127.0.0.1:{port}/#token={TOKEN}")
            page.goto(f"http://127.0.0.1:{port}/#/documents/{doc['id']}")
            panel = page.locator("#doc2-panel .split-panel")
            expect(panel.locator(".filter-chip[aria-pressed=true]")).to_contain_text("CORNER COFFEE", timeout=15000)
            correct, add = page.locator("#doc2-decision").get_by_role("button", **CORRECT), page.locator("#doc2-add-line")
            correct.click()
            form = open_form(page, expect)
            form.get_by_label("Item").fill("Bag fee")
            form.get_by_label("Line total").fill("0.50")
            holding.append(True)  # From here the page's document refresh waits.
            form.get_by_role("button", name="Save").click()
            for _ in range(100):
                if held:
                    break
                page.wait_for_timeout(50)
            assert held, "the refresh after the add was never requested"
            panel.get_by_role("button", name=re.compile("TOWN BAKERY")).click()  # Another record while the refresh is pending.
            expect(panel.locator(".filter-chip[aria-pressed=true]")).to_contain_text("TOWN BAKERY")
            expect(page.locator("#doc2-record-title")).to_contain_text("TOWN BAKERY")
            holding.clear()
            for route in held:
                route.continue_()
            page.wait_for_timeout(1500)  # The page's remaining refreshes land.
            expect(page.locator("#doc2-record-title")).to_contain_text("TOWN BAKERY")
            expect(page.locator("#doc2-decision").get_by_role("button", **CORRECT)).to_have_attribute("aria-expanded", "false")
            assert not page.evaluate("document.activeElement && document.activeElement.id === 'doc2-add-line'")
            expect(add).to_be_hidden()
            with manager.store.connection() as db:
                lines = [tuple(row) for row in db.execute("SELECT receipt_id,description,line_total_minor FROM receipt_items WHERE added_key IS NOT NULL")]
            assert lines == [(first, "Bag fee", 50)] and other != first
            assert failures == []
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def query_count(manager, receipt_id):
    with manager.store.connection() as db:
        return db.execute("SELECT count(*) FROM receipt_items WHERE receipt_id=?", (receipt_id,)).fetchone()[0]


@browser_test
def test_cr3_a_line_you_added_past_the_two_hundredth_row_is_still_drawn_marked_and_the_rest_stay_capped(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect

    def seed_long(manager, model):
        """A receipt read with its lines, then 240 more read lines copied in (the fake model can't read that many), then a line added."""
        long = record_receipt(manager, model, name="long-market.png", merchant="LONG MARKET")
        rid = long["record_id"]
        with manager.store.connection() as db:
            columns = [row[1] for row in db.execute("PRAGMA table_info(receipt_items)") if row[1] not in ("id", "position")]
            first = db.execute("SELECT max(position) FROM receipt_items WHERE receipt_id=?", (rid,)).fetchone()[0]
            for number in range(1, 241):
                db.execute(f"INSERT INTO receipt_items({','.join(columns)},position) SELECT {','.join(columns)},? FROM receipt_items "
                           "WHERE receipt_id=? AND position=1", (first + number, rid))
        manager.ledger.add_item(rid, "1" * 32, {"description": "Bag fee", "price": "0.50"})
        return {"long_doc": long["doc_id"], "long_record": rid}

    with document_server(tmp_path, TOKEN, seed=seed_long) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        failures = watch_errors(page)
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        open_document(page, base, ids["long_doc"])
        assert added(manager, "receipt_items", ids["long_record"]) == [("Bag fee", 50)]
        row = page.locator("tr[data-added]")
        expect(row).to_have_count(1)
        expect(row).to_contain_text("Bag fee")
        expect(row).to_contain_text("Added by you")
        total = query_count(manager, ids["long_record"])
        assert total > 240
        assert page.locator("table.ledger-rows tbody tr").count() == 201
        expect(page.get_by_text(f"Showing 201 of {total} rows.")).to_be_visible()
        # The added row past the cap takes Correct and Delete like any other, and they act on that row alone.
        assert row.locator("button").all_inner_texts() == ["Correct", "Delete"]
        first_read = page.locator("table.ledger-rows tbody tr").first
        assert first_read.locator("button").all_inner_texts()[-2:] == ["Correct", "Delete"]  # A read row also has its Find.
        with manager.store.connection() as db:
            read_before = [tuple(r) for r in db.execute("SELECT position,description,line_total_minor FROM receipt_items WHERE receipt_id=? "
                                                        "AND added_key IS NULL ORDER BY position", (ids["long_record"],))]
        versions = len(chain(manager, "receipt", ids["long_record"]))
        page.locator("#doc2-decision").get_by_role("button", **CORRECT).click()
        row.get_by_role("button", name="Correct Bag fee").click()
        page.locator(".doc2-row-form").get_by_label("Line total").fill("0.75")
        page.locator(".doc2-row-form").get_by_role("button", name="Save").click()
        expect(page.locator("tr[data-added]")).to_contain_text("0.75")
        assert added(manager, "receipt_items", ids["long_record"]) == [("Bag fee", 75)]
        assert len(chain(manager, "receipt", ids["long_record"])) == versions + 1
        page.locator("#doc2-decision").get_by_role("button", **CORRECT).click()
        page.locator("tr[data-added]").get_by_role("button", name="Delete Bag fee").click()
        confirm_dialog(page, expect, accept=True)
        expect(page.locator("tr[data-added]")).to_have_count(0)
        assert added(manager, "receipt_items", ids["long_record"]) == []
        with manager.store.connection() as db:
            assert [tuple(r) for r in db.execute("SELECT position,description,line_total_minor FROM receipt_items WHERE receipt_id=? "
                                                 "AND added_key IS NULL ORDER BY position", (ids["long_record"],))] == read_before
        assert failures == []
        browser.close()
