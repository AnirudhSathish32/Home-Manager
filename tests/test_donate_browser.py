"""Opt-in browser test for Donate documents: checking a receipt beside its original, blacking out an area, donating."""

import io
import json
import os
import re
import socket
import threading
import time
import zipfile
from pathlib import Path

from PIL import Image
import pytest
import uvicorn

from donation_fixtures import confirm, correct, record_receipt, wait_for_review
from home_manager.app.api import create_app
from home_manager.library.scanner import ScanLimits
from model_server import vision_answer
from seed_documents import document_server
from test_ui_parity import browser_test


@pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in local browser test")
def test_real_browser_checks_and_donates_a_receipt(tmp_path, local_model):
    playwright = pytest.importorskip("playwright.sync_api")
    from home_manager.documents.reasoning import ReasoningConfig
    from home_manager.finance.ledger import HouseholdConfig
    from test_donations import DESCRIBE
    from test_extraction import RECEIPT, classification, identity, receipt_items, receipt_summary
    from test_receipts import make_receipt
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    app = create_app(tmp_path / "control", "browser-test-token", port, ScanLimits(stability_seconds=0))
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
        make_receipt(manager.store.library.inbox / "cafe.png")
        local_model["output"] = vision_answer("\n".join(RECEIPT))
        manager.configure_vision(local_model["config"])
        manager.start_inbox()
        manager.future.result(timeout=30)
        manager.configure_reasoning(ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning"))
        manager.configure_household(HouseholdConfig(auto_identify_items=False))
        doc = manager.store.documents()["items"][0]
        local_model["outputs"] = [classification(), receipt_summary(), identity(), receipt_items(), DESCRIBE, {"rewards": []}]
        manager.start_extraction(doc["id"], manager.receipts.history(doc["id"])[0]["id"])
        manager.future.result(timeout=30)
        with playwright.sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 768}, accept_downloads=True)
            failures = []
            page.on("pageerror", lambda error: failures.append(str(error)))
            page.goto(f"http://127.0.0.1:{port}/#token=browser-test-token")
            # Donate is a Settings tab now, not a sidebar link; the route stays.
            playwright.expect(page.locator("#nav-home")).to_be_visible()
            page.goto(f"http://127.0.0.1:{port}/#/donate")
            candidates = page.locator("#donate-candidates")
            playwright.expect(candidates).to_contain_text("Receipt", timeout=15000)
            candidates.get_by_role("button", name="Check").click()
            playwright.expect(page.locator("#donate-check-title")).to_contain_text("Check this receipt")
            # Decision in view: the original, the values and Finish check together at 1366×768.
            box = page.locator("#donate-finish").bounding_box()
            assert box and box["y"] + box["height"] <= 768
            assert page.locator("#donate-image").bounding_box()["x"] < page.locator("#donate-fields").bounding_box()["x"]
            total = page.locator('#donate-fields tr[data-name="total_minor"]')
            playwright.expect(total).to_contain_text("25.00 USD")
            total.get_by_role("button", name="Correct").click()
            merchant = page.locator("#donate-field-merchant")
            merchant.fill("Local Test Cafe Inc")
            playwright.expect(page.locator('#donate-fields tr[data-name="merchant"]').get_by_role("button", name="Fixed")).to_have_attribute("aria-pressed", "true")
            page.locator("#donate-rows-complete").check()
            # Black out an area by dragging across the page.
            page.locator("#donate-redact").click()
            frame = page.locator("#donate-frame").bounding_box()
            page.mouse.move(frame["x"] + 10, frame["y"] + 10)
            page.mouse.down()
            page.mouse.move(frame["x"] + 60, frame["y"] + 40)
            page.mouse.up()
            playwright.expect(page.locator(".donate-box:not(.pending)")).to_have_count(1)
            page.locator("#donate-finish").click()
            playwright.expect(page.locator("#toasts")).to_contain_text("ready to donate")
            playwright.expect(page.locator("#donate-checks")).to_contain_text("Ready to donate")
            page.locator("#donate-donor").fill("d07")
            with page.expect_download() as download:
                page.locator("#donate-export").click()
            saved = tmp_path / "bundle.zip"
            download.value.save_as(saved)
            with zipfile.ZipFile(saved) as bundle:
                manifest = json.loads(bundle.read("manifest.json"))
                case = manifest["cases"][0]
                answers = json.loads(bundle.read(f"cases/{case['case_id']}/answers.json"))
            assert manifest["donor"] == "d07" and case["redacted"] is True
            assert answers["fields"]["merchant"] == {"value": "Local Test Cafe Inc", "state": "fixed"}
            assert answers["fields"]["total_minor"] == {"value": 2500, "state": "correct"} and answers["rows_complete"] is True
            assert answers["fields"]["tip_minor"]["state"] == "unchecked"
            check_id = manager.donations().checks()[0]["id"]
            page.goto(f"http://127.0.0.1:{port}/#/donate/{check_id}")
            playwright.expect(page.locator("#donate-save")).to_have_text("Change answers")
            if os.environ.get("DONATE_SCREENSHOT"):
                page.screenshot(path=os.environ["DONATE_SCREENSHOT"])
            for width in (390, 768, 1366, 1440):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
                # Every choice (Correct, Fixed, Not checked) of every field lies inside the values table's visible wrapper, so none is clipped.
                wrap = page.locator("#donate-fields").locator("xpath=ancestor::div[contains(@class,'table-wrap')]").bounding_box()
                choices = page.locator("#donate-fields .donate-check button")
                assert choices.count() >= 3 and choices.count() % 3 == 0
                for number in range(choices.count()):
                    choice = choices.nth(number).bounding_box()
                    assert choice and choice["width"] > 0, (width, number)
                    assert wrap["x"] <= choice["x"] and choice["x"] + choice["width"] <= wrap["x"] + wrap["width"] + .5, (width, number, choice, wrap)
            assert failures == []
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


# The Donate page for checks built from a review (specs/donate-from-viewer: FR-08 to FR-10, FR-12, FR-13; SC-11, SC-12, SC-15, SC-16; OD-7, OD-8, OD-9) ---

TOKEN = "donate-page-test"
NO_OVERFLOW = "document.documentElement.scrollWidth <= window.innerWidth"
WORKED_OUT_TIP = {"total": {"label": "Total", "text": "13.49"}, "bill": {"label": "Subtotal", "text": "11.49"}, "total_minor": 1349, "bill_minor": 1149}
BUILT_WORDING = "Worked out by the app, not read from the document, so it isn't checked."
ADVICE_WORDING = "Worked out by the app: check whether the document prints it"


def rows_of(manager, where="1=1"):
    with manager.store.connection() as db:
        return [dict(row) for row in db.execute(f"SELECT * FROM donation_checks WHERE {where} ORDER BY id")]


def work_out(manager, record_id):
    """What a dining receipt with its tip worked out from two printed lines and no printed subtotal looks like to the record: the stored flag and a
    subtotal that isn't the one the reading printed (the model's header keeps 11.50), as a recorded reading of it would leave them."""
    with manager.store.connection() as db:
        db.execute("UPDATE receipts SET tip_minor=300, tip_worked_out_json=?, subtotal_minor=1000 WHERE id=?", (json.dumps(WORKED_OUT_TIP), record_id))


def finished_by_hand(manager, record_id, opened=True):
    """A check made by hand and finished, as the Donate page leaves one (its view was opened to fill it in)."""
    donations = manager.donations()
    check = donations.start("receipt", record_id)
    donations.save(check["id"], {"merchant": {"text": "PLAIN CAFE", "state": "correct"}}, finish=True)
    if opened:
        donations.get(check["id"], opened=True)
    return check["id"]


def download(page, button):
    with page.expect_download() as download:
        button.click()
    return download.value


def seed_checks(manager, model):
    ids = {}
    built = record_receipt(manager, model, name="built-deli.png", merchant="BUILT DELI")  # Confirmed with its total corrected, then donated: built.
    correct(manager, "receipt", built["record_id"], total="12.99")
    confirm(manager, "receipt", built["record_id"])
    ids["built"] = manager.donations().donate("receipt", built["record_id"])["id"]
    tip = record_receipt(manager, model, name="tip-diner.png", merchant="TIP DINER")  # A tip and subtotal the app worked out (OD-8).
    work_out(manager, tip["record_id"])
    confirm(manager, "receipt", tip["record_id"])
    ids["tip"] = manager.donations().donate("receipt", tip["record_id"])["id"]
    plain = record_receipt(manager, model, name="plain-cafe.png", merchant="PLAIN CAFE")  # Checked by hand and finished.
    ids["manual"] = finished_by_hand(manager, plain["record_id"])
    advice = record_receipt(manager, model, name="advice-diner.png", merchant="ADVICE DINER")  # A draft by hand on a receipt the app worked out.
    work_out(manager, advice["record_id"])
    ids["advice"] = manager.donations().start("receipt", advice["record_id"])["id"]
    trash = record_receipt(manager, model, name="trash-bistro.png", merchant="TRASH BISTRO")
    ids["trash_record"] = trash["record_id"]
    return ids


def row_with(page, name):
    return page.locator("#donate-checks tr").filter(has_text=name)


@browser_test
def test_the_donate_page_lists_built_and_manual_checks_locks_a_built_view_and_donates_both(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed_checks) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768}, accept_downloads=True)
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(f"{base}/#token={TOKEN}")
        page.goto(f"{base}/#/donate")
        expect(page.locator("#donate-checks")).to_contain_text("Built Deli - Lunch")

        # FR-10: both kinds, each with its file type and where its answers came from. OD-7: built checks nobody opened carry the mark and are
        # counted; a check by hand never does.
        built, manual = row_with(page, "Built Deli - Lunch"), row_with(page, "Plain Cafe - Lunch")
        expect(built).to_contain_text("From your review")
        expect(built).to_contain_text("Scan")
        expect(manual).to_contain_text("Checked here")
        expect(built).to_have_attribute("data-not-opened", "")
        expect(row_with(page, "Tip Diner - Lunch")).to_have_attribute("data-not-opened", "")
        assert manual.get_attribute("data-not-opened") is None
        expect(page.locator("[data-not-opened]")).to_have_count(2)
        expect(page.locator("#donate-review-reminder")).to_have_text("2 checks not opened yet. Open each to black out account numbers and other details before you save the donation file.")
        assert row_with(page, "Advice Diner - Lunch").locator("input").is_disabled()  # A draft can't be ticked.
        expect(page.locator("#donate-selection")).to_have_text("3 ticked · a file holds at most 200")

        # The built view keeps its answers locked; the area and the file type are still the person's (SC-11, SC-16).
        built.get_by_role("link", name="Built Deli - Lunch").click()
        expect(page.locator("#donate-check-title")).to_contain_text("Check this receipt")
        expect(page.locator("#donate-built-note")).to_contain_text("follows your review")
        expect(page.locator("#donate-edit-answers")).to_be_visible()
        expect(page.locator("#donate-finish")).to_be_hidden()
        expect(page.locator("#donate-save")).to_have_text("Save")
        page.locator("#donate-redact").click()
        frame = page.locator("#donate-frame").bounding_box()
        page.mouse.move(frame["x"] + 10, frame["y"] + 10)
        page.mouse.down()
        page.mouse.move(frame["x"] + 60, frame["y"] + 40)
        page.mouse.up()
        expect(page.locator(".donate-box:not(.pending)")).to_have_count(1)
        page.locator("#donate-source-kind").select_option("phone_photo")
        for field in page.locator("#donate-fields input").all():
            assert field.is_disabled()
        kind = page.locator("select#donate-field-receipt_kind")  # The receipt's kind is a checked value too, one of the four (locked like the rest).
        expect(kind).to_have_value("general")
        assert kind.locator("option").all_inner_texts() == ["Fuel", "Dining", "Grocery", "General"] and kind.is_disabled()
        for button in page.locator("#donate-fields .donate-check button").all():
            assert button.is_disabled()
        assert page.locator("#donate-source-kind").is_enabled() and page.locator("#donate-clear-boxes").is_enabled()
        page.locator("#donate-save").click()
        expect(page.locator("#toasts")).to_contain_text("Saved")
        expect(page.locator("#donate-built-note")).to_be_visible()
        saved = rows_of(manager, f"id={ids['built']}")[0]
        assert (saved["built_from"], saved["status"], saved["source_kind"]) == ("review", "checked", "phone_photo")
        assert len(json.loads(saved["redactions_json"])) == 1 and saved["opened_at"] is not None
        assert json.loads(saved["answers_json"])["fields"]["total_minor"] == {"value": 1299, "state": "fixed"}

        # Open document: the document's own page at the version this check is of, and back again.
        page.locator("#donate-open-document").click()
        expect(page).to_have_url(f"{base}/#/documents/{saved['document_id']}?version={saved['blob_hash']}")
        page.wait_for_selector("#doc2-panel:not([hidden]) #doc2-steps li")
        expect(page.locator("#doc2-record-title")).to_contain_text("Built Deli")
        page.go_back()
        expect(page.locator("#donate-check-view")).to_be_visible()

        # Back on the list the mark and the count have gone for that check; the other is still waiting.
        page.locator("#donate-check-view .back-link").click()
        expect(page.locator("[data-not-opened]")).to_have_count(1)
        expect(page.locator("#donate-review-reminder")).to_have_text("1 check not opened yet. Open it to black out account numbers and other details before you save the donation file.")
        expect(built).to_contain_text("From your review")

        # OD-8 a: a worked-out value is marked in a built check and stays Not checked (the app can't say it is correct).
        row_with(page, "Tip Diner - Lunch").get_by_role("link", name="Tip Diner - Lunch").click()
        expect(page.locator("#donate-built-note")).to_be_visible()
        for name in ("tip_minor", "subtotal_minor"):
            line = page.locator(f'#donate-fields tr[data-name="{name}"]')
            expect(line.locator(".donate-worked-out")).to_have_text(BUILT_WORDING)
            expect(line.locator('button[aria-pressed="true"]')).to_have_attribute("data-state", "unchecked")
        assert page.locator('#donate-fields tr[data-name="total_minor"] .donate-worked-out').count() == 0
        page.set_viewport_size({"width": 1366, "height": 768})
        # Edit answers here asks first, then turns it into a draft whose fields are Not checked and whose marker is advice (OD-11).
        page.locator("#donate-edit-answers").click()
        expect(page.locator("#confirm-dialog")).to_be_visible()
        page.locator("#confirm-cancel").click()
        assert rows_of(manager, f"id={ids['tip']}")[0]["built_from"] == "review"
        page.locator("#donate-edit-answers").click()
        page.locator("#confirm-accept").click()
        expect(page.locator("#donate-built-note")).to_be_hidden()
        expect(page.locator("#donate-finish")).to_be_visible()
        expect(page.locator('#donate-fields tr[data-name="merchant"]')).to_have_attribute("data-state", "unchecked")
        expect(page.locator('#donate-fields tr[data-name="tip_minor"] .donate-worked-out')).to_have_text(ADVICE_WORDING)
        reopened = rows_of(manager, f"id={ids['tip']}")[0]
        assert (reopened["built_from"], reopened["status"]) == (None, "draft")
        assert {field["state"] for field in json.loads(reopened["answers_json"])["fields"].values()} <= {"unchecked", "fixed"}

        # A check by hand on a receipt the app worked out: the advice wording beside Subtotal; the person still decides.
        page.goto(f"{base}/#/donate/{ids['advice']}")
        line = page.locator('#donate-fields tr[data-name="subtotal_minor"]')
        expect(line.locator(".donate-worked-out")).to_have_text(ADVICE_WORDING)
        expect(line.locator("button").first).to_be_enabled()
        assert rows_of(manager, f"id={ids['advice']}")[0]["status"] == "draft"

        # SC-12: Save donation file carries both kinds, the box (SC-11) and the chosen file type (SC-16).
        page.goto(f"{base}/#/donate")
        expect(page.locator("#donate-checks")).to_contain_text("Built Deli - Lunch")
        expect(page.locator("#donate-selection")).to_have_text("2 ticked · a file holds at most 200")  # The reopened draft left the file.
        saved_zip = tmp_path / "bundle.zip"
        (download(page, page.locator("#donate-export"))).save_as(saved_zip)
        with zipfile.ZipFile(saved_zip) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
            cases = {case["answers_from"]: case for case in manifest["cases"]}
            assert sorted(case["answers_from"] for case in manifest["cases"]) == ["check", "review"]
            case = cases["review"]
            assert (case["source_kind"], case["redacted"]) == ("phone_photo", True)
            assert json.loads(bundle.read(f"cases/{case['case_id']}/answers.json"))["fields"]["total_minor"] == {"value": 1299, "state": "fixed"}
            picture = Image.open(io.BytesIO(bundle.read(case["original"]))).convert("RGB")
        x, y = round(35 / frame["width"] * picture.width), round(25 / frame["height"] * picture.height)
        assert picture.getpixel((x, y)) == (0, 0, 0)  # The page centre of the box is black in the donated copy.
        assert all(row["exported_in"].startswith("donation-") and row["exported_at"] for row in rows_of(manager, f"id IN ({ids['built']},{ids['manual']})"))
        # The list remembers the file: those checks now say so and start unticked.
        expect(row_with(page, "Built Deli - Lunch")).to_contain_text("In donation-")
        expect(page.locator("#donate-checks input:checked")).to_have_count(0)
        expect(page.locator("#donate-selection")).to_have_text("0 ticked · a file holds at most 200")

        # A check whose document is in Trash (an upgraded library can hold one) says why it can't be donated, naming it, and writes no file.
        later = finished_by_hand(manager, ids["trash_record"])
        with manager.store.connection() as db:
            db.execute("UPDATE occurrences SET deleted_at='2026-11-01T00:00:00Z' WHERE id=(SELECT document_id FROM donation_checks WHERE id=?)", (later,))
        page.reload()
        expect(row_with(page, "Trash Bistro - Lunch").locator("input")).to_be_checked()
        files = len(list((manager.store.root / "Donations" / "exports").glob("donation-*.zip")))
        page.locator("#donate-export").click()
        expect(page.locator("#toasts")).to_contain_text("Trash Bistro - Lunch: Its document is in Trash.")
        assert len(list((manager.store.root / "Donations" / "exports").glob("donation-*.zip"))) == files
        assert rows_of(manager, f"id={later}")[0]["exported_in"] is None

        for width in (390, 768, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate(NO_OVERFLOW), width
            page.goto(f"{base}/#/donate/{ids['built']}")
            expect(page.locator("#donate-built-note")).to_be_visible()
            assert page.evaluate(NO_OVERFLOW), width
            page.goto(f"{base}/#/donate")
            expect(page.locator("#donate-checks")).to_contain_text("Built Deli - Lunch")
        assert failures == []
        browser.close()


def seed_bulk(manager, model):
    """Three confirmed phone photos, two confirmed text PDFs, one phone photo the app verified itself (accepted, so it counts too) and one phone photo
    waiting for review (never counted); the page's counts are these over whatever the base seed already holds."""
    before = manager.donations().reviewed_counts()
    for number in (1, 2, 3):
        confirm(manager, "receipt", record_receipt(manager, model, name=f"photo-{number}.png", merchant=f"PHOTO SHOP {number}", form="phone_photo")["record_id"])
    for number in (4, 5):
        confirm(manager, "receipt", record_receipt(manager, model, name=f"pdf-{number}.png", merchant=f"PDF SHOP {number}", form="native_pdf")["record_id"])
    record_receipt(manager, model, name="auto-6.png", merchant="AUTO SHOP 6", form="phone_photo")
    waiting = record_receipt(manager, model, name="wait-7.png", merchant="WAIT SHOP 7", form="phone_photo")
    wait_for_review(manager, "receipt", waiting["record_id"])
    return {"before": before}


@browser_test
def test_sc15_the_bulk_panel_counts_by_type_adds_in_batches_and_leaves_added_checks_not_opened(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed_bulk) as (base, ids, manager), playwright.sync_playwright() as driver:
        before = ids["before"]
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900})
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(f"{base}/#token={TOKEN}")
        page.goto(f"{base}/#/donate")
        photos, pdfs = before["kinds"]["phone_photo"] + 4, before["kinds"]["native_pdf"] + 2  # The app-verified photo counts; the waiting one doesn't.
        expect(page.locator("#donate-bulk-phone_photo")).to_contain_text(f"{photos} waiting")
        expect(page.locator("#donate-bulk-native_pdf")).to_contain_text(f"{pdfs} waiting")
        assert rows_of(manager) == []  # Looking adds nothing.

        status = page.locator("#donate-bulk-status")
        page.locator("#donate-bulk-add-phone_photo").click()
        expect(status).to_have_text(f"Added {photos} documents.", timeout=120000)
        expect(page.locator("#donate-bulk-phone_photo")).to_contain_text("0 waiting")
        page.locator("#donate-bulk-all").click()
        expect(status).to_have_text(f"Added {pdfs + before['kinds']['scan'] + before['kinds']['screenshot'] + before['kinds']['image_pdf']} documents.", timeout=120000)
        added = len(rows_of(manager))
        page.locator("#donate-bulk-all").click()
        expect(status).to_have_text("Added 0 documents.", timeout=60000)
        assert len(rows_of(manager)) == added
        assert all(row["built_from"] == "review" and row["status"] == "checked" and row["opened_at"] is None for row in rows_of(manager))

        # OD-7: every added check is Not opened, and the reminder counts them; opening each takes the mark and the reminder away.
        marks = page.locator("[data-not-opened]")
        expect(marks).to_have_count(added)
        expect(page.locator("#donate-review-reminder")).to_have_text(f"{added} checks not opened yet. Open each to black out account numbers and other details before you save the donation file.")
        expect(page.locator("#donate-selection")).to_have_text(f"{added} ticked · a file holds at most 200")
        for opened in range(added):
            with page.expect_response(re.compile(r"/api/donations/checks/\d+$")):  # The view's own request is what marks it opened.
                page.locator("[data-not-opened] a").first.click()
            expect(page.locator("#donate-built-note")).to_be_visible()
            page.go_back()
            expect(marks).to_have_count(added - opened - 1)
        expect(page.locator("#donate-review-reminder")).to_be_hidden()
        assert all(row["opened_at"] is not None for row in rows_of(manager))
        assert failures == []
        browser.close()


@browser_test
def test_a_donation_file_holds_200_so_the_page_ticks_200_refuses_more_and_remembers_the_file(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect

    def seed_many(manager, model):
        receipt = record_receipt(manager, model, name="many.png", merchant="MANY SHOP")
        first = finished_by_hand(manager, receipt["record_id"])
        with manager.store.connection() as db:  # 209 more finished checks on the same document, each for its own (synthetic) record id.
            columns = [row[1] for row in db.execute("PRAGMA table_info(donation_checks)") if row[1] not in ("id", "record_id")]
            for number in range(209):
                db.execute(f"INSERT INTO donation_checks (record_id,{','.join(columns)}) SELECT ?,{','.join(columns)} FROM donation_checks WHERE id=?", (900000 + number, first))
        return {"first": first}

    with document_server(tmp_path, TOKEN, seed=seed_many) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, accept_downloads=True)
        requests, failures = [], []
        page.on("request", lambda request: requests.append(request.url) if "/api/donations/bundles" in request.url else None)
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(f"{base}/#token={TOKEN}")
        page.goto(f"{base}/#/donate")
        expect(page.locator("#donate-checks tr")).to_have_count(210)
        expect(page.locator("#donate-checks input:checked")).to_have_count(200)
        expect(page.locator("#donate-selection")).to_have_text("200 ticked · a file holds at most 200")
        page.locator("#donate-checks input:not(:checked)").first.check()
        expect(page.locator("#donate-selection")).to_have_text("201 ticked · a file holds at most 200")
        page.locator("#donate-export").click()
        expect(page.locator("#toasts")).to_contain_text("at most 200")
        assert requests == []  # Refused on the page, before any request.
        page.locator("#donate-checks input:checked").last.uncheck()
        saved = tmp_path / "bundle.zip"
        download(page, page.locator("#donate-export")).save_as(saved)
        with zipfile.ZipFile(saved) as bundle:
            assert len(json.loads(bundle.read("manifest.json"))["cases"]) == 200
        # After the file the 200 say where they went and start unticked; the other 10 are ticked.
        expect(page.locator("#donate-selection")).to_have_text("10 ticked · a file holds at most 200", timeout=30000)
        expect(page.locator("#donate-checks tr").filter(has_text="In donation-")).to_have_count(200)
        page.reload()
        expect(page.locator("#donate-checks input:checked")).to_have_count(10)
        expect(page.locator("#donate-checks tr").filter(has_text="In donation-")).to_have_count(200)
        assert failures == []
        browser.close()


# The model's reading of the text: the Donate page wording and the export notice (specs/donate-raw-replies: FR-06 (UI), FR-07; SC-07, SC-01.8, SC-02.2; OD-3; R1, R2) ---

LIST_WORDING = ("The file holds each original (with any parts you blacked out), your checked answers, what Home Manager read, and the model's reading of the "
                "document's text, word for word. If you black out anything on a document, its reading of the text is left out.")
HINT_TODAY = ("Black out account numbers, Social Security numbers and anything else you'd rather not share: drag across it on the page. "
              "Only the donated copy is changed.")
HINT_ADDED = "Blacking out any area also leaves the model's reading of this document's text out of the donation."
INDEX_PATH = Path(__file__).resolve().parent.parent / "src" / "home_manager" / "app" / "static" / "index.html"


def test_sc07_each_sentence_is_static_text_in_index_html_once_and_the_page_gains_no_control_or_inline_code():
    """SC-07.5 – .7 (R1, R2): found once by grep of index.html, the donate panel inventory still equals CH-3, and the CSP's inputs are unchanged."""
    import donate_raw_replies_fixtures as dr
    text = INDEX_PATH.read_text(encoding="utf-8")
    assert text.count(LIST_WORDING) == 1 and text.count(HINT_ADDED) == 1
    assert text.count(HINT_TODAY + " " + HINT_ADDED) == 1  # Appended inside today's paragraph, after one space.
    assert dr.panel_inventory(INDEX_PATH) == {key: dr.ch_json("ch3-donate-panel.json")[key] for key in ("ids", "controls")}
    assert 'style="' not in text and not re.search(r"<script(?![^>]*\bsrc=)", text) and not re.search(r"\son[a-z]+\s*=", text)


def seed_readings(*, carried=1, redacted=0):
    """Seed finished checks of receipt photos: `carried` whose reading goes into the donation, then `redacted` with a black-out box (its reading is left out)."""
    import donate_raw_replies_fixtures as dr

    def seed(manager, model):
        ids = {"carried": [], "redacted": []}
        for number in range(carried + redacted):
            case = f"PH{number}"
            found = dr.fx_ph(manager, model, case=case, name=f"reading-{number}.png", merchant=f"READ SHOP {number}")
            boxed = number >= carried
            ids["redacted" if boxed else "carried"].append(dr.hand_check(manager, found["record_id"], dr.BOX if boxed else None, merchant=f"READ SHOP {number}"))
        return ids
    return seed


@browser_test
def test_sc07_the_donate_page_says_the_file_holds_the_models_reading_on_the_list_view_and_the_check_view(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    import donate_raw_replies_fixtures as dr
    with document_server(tmp_path, TOKEN, seed=seed_readings()) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768}, accept_downloads=True)
        failures, policies = [], []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.on("response", lambda response: policies.append(response.headers.get("content-security-policy")) if response.url.rstrip("/") == base else None)
        page.goto(f"{base}/#token={TOKEN}")
        page.goto(f"{base}/#/donate")
        expect(page.locator("#donate-checks")).to_contain_text("Read Shop 0")
        ready = page.locator('section[aria-labelledby="donate-ready-title"]')
        assert ready.locator("> p").first.inner_text() == "Only checked documents can be donated. " + LIST_WORDING  # SC-07.2
        expect(ready.locator("> p.muted.small").first).to_be_visible()
        page.locator("#donate-checks").get_by_role("link", name="Read Shop 0").click()  # SC-07.3
        expect(page.locator("#donate-check-title")).to_contain_text("Check this receipt")
        hint = page.locator("#donate-clear-boxes").locator("xpath=..").locator("xpath=following-sibling::p[1]")
        assert hint.inner_text() == HINT_TODAY + " " + HINT_ADDED  # SC-07.4
        # SC-07.6: no new control and no opt-out. The page's markup equals CH-3 (test above); here every CH-3 id is still on the live page and the two
        # views hold the same buttons as before (rows and fields the script adds later carry their own ids).
        want = dr.ch_json("ch3-donate-panel.json")
        live = set(page.evaluate("[...document.querySelectorAll('#donate-panel [id]')].map(node => node.id)"))
        assert set(want["ids"]) - {"donate-panel"} <= live
        buttons = page.evaluate("[...document.querySelectorAll('#donate-list-view > button, #donate-check-view button[id]')].map(node => node.id)")
        assert set(buttons) <= {control[1] for control in want["controls"] if control[0] == "button"}
        assert not policies or all("'unsafe-inline'" not in (policy or "") for policy in policies)  # SC-07.7
        assert failures == []
        browser.close()


def expected_notice(name, cases, reading):
    return (f"Saved {name} with {cases} document{'' if cases == 1 else 's'}. Hand it to the person collecting donations; nothing was sent."
            + (f" {reading} of them include the model's reading of the text." if reading else ""))


@browser_test
def test_sc01_8_the_notice_says_how_many_documents_include_the_models_reading_of_the_text(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed_readings(carried=2, redacted=1)) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, accept_downloads=True)
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(f"{base}/#token={TOKEN}")
        page.goto(f"{base}/#/donate")
        expect(page.locator("#donate-checks tr")).to_have_count(3)
        page.locator(f'#donate-checks input[value="{ids["redacted"][0]}"]').uncheck()  # The redacted one (SC-02.2) waits for the second file.
        expect(page.locator("#donate-selection")).to_have_text("2 ticked · a file holds at most 200")
        first = download(page, page.locator("#donate-export"))  # Two carried checks: "2 of them" (SC-01.8).
        expect(page.locator("#toasts .toast-body p").last).to_have_text(expected_notice(first.suggested_filename, 2, 2))
        expect(page.locator("#donate-selection")).to_have_text("1 ticked · a file holds at most 200", timeout=30000)
        second = download(page, page.locator("#donate-export"))  # Only the check with a black-out: nothing appended (SC-02.2).
        expect(page.locator("#toasts .toast-body p").last).to_have_text(expected_notice(second.suggested_filename, 1, 0))
        assert "model's reading" not in page.locator("#toasts .toast-body p").last.inner_text()
        assert failures == []
        browser.close()


@browser_test
def test_sc01_8_one_carried_document_says_one_of_them_includes_the_reading_in_the_contract_wording(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed_readings()) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, accept_downloads=True)
        page.goto(f"{base}/#token={TOKEN}")
        page.goto(f"{base}/#/donate")
        expect(page.locator("#donate-selection")).to_have_text("1 ticked · a file holds at most 200")
        saved = download(page, page.locator("#donate-export"))
        expect(page.locator("#toasts .toast-body p").last).to_have_text(expected_notice(saved.suggested_filename, 1, 1))
        browser.close()
