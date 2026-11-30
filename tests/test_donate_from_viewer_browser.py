"""Donate from the document page, in a real browser (specs/donate-from-viewer: SC-01, SC-02, SC-04, SC-07, SC-08, SC-13; OD-5, OD-7).

The records are drawn and recorded by tests/donation_fixtures.py on the app's own manager (synthetic data, fake models); every check row is
read back with SQL, never through the page."""
from datetime import date, timedelta
import json
import re

import pytest

from donation_fixtures import confirm, correct, record_receipt, wait_for_review
from seed_documents import document_server
from test_ui_parity import browser_test

TOKEN = "donate-viewer-test"
NO_OVERFLOW = "document.documentElement.scrollWidth <= window.innerWidth"


def checks(manager, doc_id=None):
    with manager.store.connection() as db:
        rows = db.execute("SELECT * FROM donation_checks" + ("" if doc_id is None else " WHERE document_id=?"), () if doc_id is None else (doc_id,))
        return [dict(row) for row in rows]


def seed(manager, model):
    """Receipts for each state the region shows, and a document with two versions (SC-13), all read by the fake models."""
    ids = {}
    corrected = record_receipt(manager, model, name="corner-deli.png")  # SC-02: the total corrected 12.49 → 12.99, then confirmed.
    correct(manager, "receipt", corrected["record_id"], total="12.99")
    confirm(manager, "receipt", corrected["record_id"])
    ids.update(corrected_doc=corrected["doc_id"], corrected_record=corrected["record_id"])
    plain = record_receipt(manager, model, name="plain-cafe.png", merchant="PLAIN CAFE")  # Waiting for review, nothing corrected: SC-04.
    wait_for_review(manager, "receipt", plain["record_id"])
    ids.update(plain_doc=plain["doc_id"], plain_record=plain["record_id"])
    draft = record_receipt(manager, model, name="draft-diner.png", merchant="DRAFT DINER")  # A check started by hand on the Donate page: SC-07.
    manager.donations().start("receipt", draft["record_id"])
    ids.update(draft_doc=draft["doc_id"], draft_record=draft["record_id"])
    trashed = record_receipt(manager, model, name="trash-bistro.png", merchant="TRASH BISTRO")  # OD-5.
    confirm(manager, "receipt", trashed["record_id"])
    ids.update(trashed_doc=trashed["doc_id"], trashed_record=trashed["record_id"])
    # An earlier version, made for real: the document stays in the Inbox (automatic filing off), is read, its file is rewritten and scanned
    # again (two versions, asserted by the fixture), then the version that was read is recorded. The record belongs to the first version, so
    # that version's page is an earlier one.
    old = record_receipt(manager, model, name="old-deli.png", merchant="OLD DELI", rewritten=True)
    confirm(manager, "receipt", old["record_id"])
    document = next(doc for doc in manager.store.documents()["items"] if doc["id"] == old["doc_id"])
    with manager.store.connection() as db:
        first = db.execute("SELECT blob_hash FROM receipts WHERE id=?", (old["record_id"],)).fetchone()[0]
    assert document["version_count"] == 2 and document["current_hash"] != first
    ids.update(old_doc=old["doc_id"], old_hash=first, old_record=old["record_id"])
    return ids


def open_document(page, base, doc_id, query=""):
    page.goto(f"{base}/#/documents/{doc_id}{query}")
    page.wait_for_load_state("networkidle")
    page.wait_for_selector("#doc2-panel:not([hidden]) #doc2-steps li")


@browser_test
def test_donate_from_the_document_page_states_remove_and_trash(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        region = page.locator("#doc2-donate")

        # SC-02: a confirmed receipt with a corrected total. Donate builds a finished check from the review, and nothing is opened yet (OD-7).
        open_document(page, base, ids["corrected_doc"])
        expect(page.locator("#doc2-donate-button")).to_have_text("Donate")
        assert checks(manager, ids["corrected_doc"]) == []  # Looking at the page creates nothing.
        page.locator("#doc2-donate-button").click()
        expect(page.locator("#doc2-donate-state")).to_have_text("In your donation")
        expect(region).to_contain_text("Not opened yet")
        [row] = checks(manager, ids["corrected_doc"])
        assert (row["document_id"], row["record_id"], row["status"], row["built_from"]) == (ids["corrected_doc"], ids["corrected_record"], "checked", "review")
        assert row["opened_at"] is None
        assert json.loads(row["answers_json"])["fields"]["total_minor"] == {"value": 1299, "state": "fixed"}

        # OD-7: Open shows the check view and marks it opened; back on the document page the note is gone.
        page.locator("#doc2-donate-open").click()
        expect(page.locator("#donate-check-title")).to_contain_text("Check this receipt")
        expect(page.locator("#donate-built-note")).to_be_visible()  # Drawn from the check, which the server marks opened.
        assert checks(manager, ids["corrected_doc"])[0]["opened_at"] is not None
        page.go_back()
        expect(page.locator("#doc2-donate-state")).to_have_text("In your donation")
        expect(region).not_to_contain_text("Not opened yet")

        # SC-08: Remove asks first, then the page offers Donate again, and donating again leaves one row.
        page.locator("#doc2-donate-remove").click()
        expect(page.locator("#confirm-dialog")).to_be_visible()
        expect(page.locator("#confirm-cancel")).to_be_focused()
        page.locator("#confirm-cancel").click()
        assert len(checks(manager, ids["corrected_doc"])) == 1
        page.locator("#doc2-donate-remove").click()
        page.locator("#confirm-accept").click()
        expect(page.locator("#doc2-donate-button")).to_be_visible()
        assert checks(manager, ids["corrected_doc"]) == []
        # More actions offers the same Donate as the region, and then opens the check it made.
        page.get_by_role("button", name="More actions").click()
        page.get_by_role("menuitem", name="Donate").click()
        expect(page.locator("#doc2-donate-state")).to_have_text("In your donation")
        assert len(checks(manager, ids["corrected_doc"])) == 1
        page.get_by_role("button", name="More actions").click()
        expect(page.get_by_role("menuitem", name="Open donation")).to_be_visible()
        page.keyboard.press("Escape")

        # SC-04: waiting for review with nothing corrected, so no Donate: Check and donate lands on the Donate page, where nothing exists
        # until Start checking, and then a draft opens.
        open_document(page, base, ids["plain_doc"])
        expect(page.locator("#doc2-donate-check")).to_have_text("Check and donate")
        assert page.locator("#doc2-donate-button").count() == 0
        page.get_by_role("button", name="More actions").click()
        expect(page.get_by_role("menuitem", name="Check and donate")).to_be_visible()
        page.keyboard.press("Escape")
        page.locator("#doc2-donate-check").click()
        expect(page).to_have_url(f"{base}/#/donate?record=receipt:{ids['plain_record']}")
        expect(page.locator("#donate-start")).to_contain_text("Plain Cafe - Lunch")
        assert checks(manager, ids["plain_doc"]) == []
        page.locator("#donate-start-button").click()
        expect(page).to_have_url(re.compile(r"#/donate/\d+$"))
        expect(page.locator("#donate-check-view")).to_be_visible()
        [draft] = checks(manager, ids["plain_doc"])
        assert (draft["status"], draft["built_from"]) == ("draft", None)
        # With a check now, the same link goes straight to it.
        page.goto(f"{base}/#/donate?record=receipt:{ids['plain_record']}")
        expect(page).to_have_url(f"{base}/#/donate/{draft['id']}")

        # SC-07: a draft made by hand shows Open check, never Donate, and stays as it was.
        before = checks(manager, ids["draft_doc"])
        open_document(page, base, ids["draft_doc"])
        expect(page.locator("#doc2-donate-open")).to_have_text("Open check")
        assert page.locator("#doc2-donate-button").count() == 0
        assert checks(manager, ids["draft_doc"]) == before  # The draft is as it was.
        page.locator("#doc2-donate-open").click()
        expect(page).to_have_url(f"{base}/#/donate/{before[0]['id']}")
        expect(page.locator("#donate-check-view")).to_be_visible()

        # OD-5: Move to Trash deletes the check; after Restore the page offers Donate again, and the database holds no check for it.
        # The page is opened by its address in a fresh load, with no list drawn first: Move and Delete still find their folders.
        open_document(page, base, ids["trashed_doc"])
        page.reload()
        expect(page.locator("#doc2-donate-button")).to_be_visible()
        page.get_by_role("button", name="More actions").click()
        page.get_by_role("menuitem", name="Move").click()
        expect(page.locator("#library-action-dialog")).to_be_visible()
        assert page.locator("#move-folder optgroup").count() == 2
        page.locator("#cancel-library-action").click()
        expect(page.locator("#library-action-dialog")).to_be_hidden()
        page.locator("#doc2-donate-button").click()
        expect(page.locator("#doc2-donate-state")).to_be_visible()
        assert len(checks(manager, ids["trashed_doc"])) == 1
        page.get_by_role("button", name="More actions").click()
        page.get_by_role("menuitem", name="Delete").click()
        page.locator("#confirm-library-action").click()
        expect(page.locator("#doc2-state")).to_contain_text("Trash")
        expect(region).to_be_hidden()
        assert checks(manager, ids["trashed_doc"]) == []
        page.get_by_role("button", name="More actions").click()
        page.get_by_role("menuitem", name="Restore").click()
        expect(page.locator("#doc2-donate-button")).to_be_visible()
        assert checks(manager, ids["trashed_doc"]) == []

        # SC-13: no Donate on a statement, on an earlier version (a document that really has two), or on a document that isn't recorded
        # (FR-02), though the latest version of that earlier document has no record at all.
        for doc_id, query in ((ids["statement_doc"], ""), (ids["old_doc"], f"?version={ids['old_hash']}"), (ids["old_doc"], ""), (ids["unread_doc"], "")):
            open_document(page, base, doc_id, query)
            expect(region).to_be_empty()
            assert page.locator("#doc2-donate button, #doc2-donate a").count() == 0
        open_document(page, base, ids["old_doc"], f"?version={ids['old_hash']}")
        expect(page.locator("#doc2-version-banner")).to_contain_text("earlier preserved version")
        expect(page.locator("#doc2-record-title")).to_have_text("Receipt from Old Deli")  # The record is shown, without Donate.
        assert failures == [], failures
        browser.close()


@browser_test
def test_a_late_answer_for_one_document_never_draws_into_the_page_of_another(tmp_path):
    """R1-2: the region is shared by every document page. A Donate (or Remove) answer that comes back after the person opened another document
    changes that document's region in no way, and acts on nothing but the first document's own check."""
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        held = []
        page.route("**/api/donations/records/*/*", lambda route: held.append(route) if route.request.method == "POST" else route.continue_())
        page.route("**/api/donations/checks/*", lambda route: held.append(route) if route.request.method == "DELETE" else route.continue_())

        def release():
            held.pop().continue_()

        # Donate: held while the person opens another document (a receipt waiting for review, so it offers Check and donate).
        open_document(page, base, ids["corrected_doc"])
        page.locator("#doc2-donate-button").click()
        page.wait_for_timeout(300)
        assert len(held) == 1 and checks(manager, ids["corrected_doc"]) == []
        page.goto(f"{base}/#/documents/{ids['plain_doc']}")
        expect(page.locator("#doc2-donate-check")).to_have_text("Check and donate")
        release()
        page.wait_for_timeout(500)
        assert len(checks(manager, ids["corrected_doc"])) == 1  # The request was sent, so A has its check, and nothing else changed.
        assert checks(manager, ids["plain_doc"]) == []
        expect(page.locator("#doc2-donate-check")).to_have_text("Check and donate")
        assert page.locator("#doc2-donate-state, #doc2-donate-open, #doc2-donate-remove").count() == 0
        # Back on A, its region reads the server again and shows its own check.
        page.goto(f"{base}/#/documents/{ids['corrected_doc']}")
        expect(page.locator("#doc2-donate-state")).to_have_text("In your donation")
        [first] = checks(manager, ids["corrected_doc"])

        # Remove: its DELETE is held while the person opens another document; the refresh after it draws nothing there.
        page.locator("#doc2-donate-remove").click()
        page.locator("#confirm-accept").click()
        page.wait_for_timeout(300)
        assert len(held) == 1
        page.goto(f"{base}/#/documents/{ids['plain_doc']}")
        expect(page.locator("#doc2-donate-check")).to_have_text("Check and donate")
        release()
        page.wait_for_timeout(500)
        expect(page.locator("#doc2-donate-check")).to_have_text("Check and donate")
        assert page.locator("#doc2-donate-button, #doc2-donate-state, #doc2-donate-remove").count() == 0
        assert checks(manager, ids["corrected_doc"]) == [] and checks(manager, ids["plain_doc"]) == []
        assert first["id"] not in [row["id"] for row in checks(manager)]
        assert failures == [], failures
        browser.close()


@browser_test
def test_a_finished_remove_on_the_same_record_reads_it_again_after_a_correction(tmp_path):
    """R2-1: Remove's DELETE is held, the same record is corrected (which reads the region again), and the DELETE then finishes. The check is gone,
    so the region must offer Donate again, not keep "In your donation" with a link to a check that no longer exists."""
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        held = []
        page.route("**/api/donations/checks/*", lambda route: held.append(route) if route.request.method == "DELETE" else route.continue_())

        open_document(page, base, ids["corrected_doc"])
        page.locator("#doc2-donate-button").click()
        expect(page.locator("#doc2-donate-state")).to_have_text("In your donation")
        assert len(checks(manager, ids["corrected_doc"])) == 1
        page.locator("#doc2-donate-remove").click()
        page.locator("#confirm-accept").click()
        for _ in range(100):  # Until the page's DELETE has reached the route.
            if held:
                break
            page.wait_for_timeout(50)
        assert len(held) == 1 and len(checks(manager, ids["corrected_doc"])) == 1

        # While the DELETE is held, the same record is corrected and saved; that draws the page's record again and reads the region again.
        page.locator("#doc2-decision").get_by_role("button", name="Correct…", exact=True).click()
        page.locator(".doc2-fields").get_by_role("button", name="Correct purchase date").click()
        form = page.locator("#doc2-decision .cc-form")
        form.get_by_label("Purchase date").fill((date.today().replace(day=1) - timedelta(days=20)).isoformat())
        expect(form.locator(".cc-preview-row").first).to_be_visible(timeout=10000)
        with page.expect_response(lambda reply: reply.request.method == "GET" and "/api/donations/records/" in reply.url):
            form.get_by_role("button", name="Save").click()  # The page draws the corrected record, and the region reads the server again.
        expect(page.locator(".doc2-fields .status-badge", has_text="Changed by")).to_have_count(2)  # The total (seeded) and now the date.
        expect(page.locator("#doc2-donate-state")).to_have_text("In your donation")  # Still the held DELETE's check, as far as the page knows.
        assert len(held) == 1

        held.pop().continue_()
        expect(page.locator("#doc2-donate-button")).to_be_visible()
        assert page.locator("#doc2-donate-state, #doc2-donate-open, #doc2-donate-remove").count() == 0
        assert checks(manager, ids["corrected_doc"]) == []
        assert failures == [], failures
        browser.close()


@browser_test
def test_donate_link_and_region_hidden_in_a_shared_library_and_fit_every_width(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed) as (base, ids, manager), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(viewport={"width": 1366, "height": 768})
        page = context.new_page()
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        expect(page.locator("#nav-donate")).to_be_visible()

        # Confirm still ends above 768 at 1366×768 with the region shown (Layout rule 1), beside a needs-review receipt.
        open_document(page, base, ids["review_doc"])
        expect(page.locator("#doc2-donate-check")).to_be_visible()
        confirm_button = page.locator("#doc2-decision").get_by_role("button", name="Confirm", exact=True)
        box = confirm_button.bounding_box()
        assert box and box["y"] + box["height"] <= 768, box
        # The region sits below the header, so it adds nothing above Confirm (secondary, outside the decision).
        assert page.locator("#doc2-donate").bounding_box()["y"] > box["y"] + box["height"]
        assert page.locator("#doc2-decision #doc2-donate").count() == 0

        for width in (390, 768, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            for doc_id in (ids["review_doc"], ids["corrected_doc"], ids["draft_doc"]):
                open_document(page, base, doc_id)
                expect(page.locator("#doc2-donate")).not_to_be_empty()
                assert page.evaluate(NO_OVERFLOW), (width, doc_id)
            open_document(page, base, ids["corrected_doc"])
            page.locator("#doc2-donate-button").click()
            expect(page.locator("#doc2-donate-state")).to_be_visible()
            assert page.evaluate(NO_OVERFLOW), width
            page.goto(f"{base}/#/donate?record=receipt:{ids['plain_record']}")
            expect(page.locator("#donate-start-button")).to_be_visible()
            assert page.evaluate(NO_OVERFLOW), width
            page.locator("#donate-start-cancel").click()
            page.goto(f"{base}/#/documents/{ids['corrected_doc']}")
            page.wait_for_selector("#doc2-donate-remove")
            page.locator("#doc2-donate-remove").click()
            page.locator("#confirm-accept").click()
            expect(page.locator("#doc2-donate-button")).to_be_visible()
        context.close()

        # SC-01: in a shared library the link and the region are gone. The session is shown to the page through its settings; the server's own
        # refusal is tested through the API (tests/test_donation_api.py).
        context = browser.new_context(viewport={"width": 1366, "height": 768})
        page = context.new_page()
        page.on("pageerror", lambda error: failures.append(str(error)))

        def shared(route):
            body = route.fetch().json()
            body["session"] = {"id": "synthetic", "label": "Shared test", "shared_at": None}
            route.fulfill(json=body)

        page.route("**/api/settings", shared)
        page.goto(f"{base}/#token={TOKEN}")
        expect(page.locator("#session-banner")).to_contain_text("Shared test")
        expect(page.locator("#nav-donate")).to_be_hidden()
        open_document(page, base, ids["corrected_doc"])
        expect(page.locator("#doc2-donate")).to_be_empty()
        assert page.locator("#doc2-donate button, #doc2-donate a").count() == 0
        context.close()
        assert failures == [], failures
        browser.close()
