"""Restoring an earlier extraction (docs/money.md "Restoring an earlier extraction"), on synthetic receipts read by the fake models."""

import json
import re

import pytest

from conftest import assert_ledger_healthy
from seed_documents import document_server
from test_document_v2_browser import TOKEN, open_document, watch_errors
from test_ui_parity import browser_test
from document_forms_fixtures import amount_on, card_replies, cite, item, library, receipt_replies, record_document
from test_dining_receipts import read_again_of

# A warehouse receipt whose text prints a second, made-up block of totals, as a bad transcription can.
LINES = ["SYNTH WAREHOUSE", "2026-10-03", "KS ORG BROCCOLI 9.89", "SILK ORG ALMOND 42.75", "SUBTOTAL 52.64", "TAX 1.97", "TOTAL 54.61",
         "SHOP CARD XXXXXXXX7572 AMOUNT: $40.00", "BALANCE SUBTOTAL 12.64", "BALANCE TOTAL 14.61"]


def replies(subtotal, total, gift=True):
    """The receipt read with the given subtotal and total lines; gift: the shop card read as a gift card."""
    summary = {"subtotal": amount_on(LINES, subtotal), "tax": amount_on(LINES, "TAX "), "total": amount_on(LINES, total),
               "tenders": [{"tender_type": "gift_card", "amount": "40.00", "last_four": "7572", "evidence": cite(LINES, LINES[7])}] if gift else []}
    return receipt_replies(LINES, "general", "Synth Warehouse", "SYNTH WAREHOUSE", "2026-10-03", summary,
                           [item(LINES, "KS ORG BROCCOLI", LINES[2], "9.89"), item(LINES, "SILK ORG ALMOND", LINES[3], "42.75")], category="groceries")


@pytest.fixture
def twice(tmp_path, local_model):
    """The receipt recorded from a good extraction, a tax correction made, then Extract again recording a bad one."""
    manager = library(tmp_path, local_model)
    try:
        _, _, good = record_document(manager, local_model, "warehouse.png", LINES, replies("SUBTOTAL 52.64", "TOTAL 54.61"))
        receipt_id = good["publication"]["id"]
        manager.ledger.correct("receipt", receipt_id, {"tax": "1.98"})
        bad = read_again_of(manager, local_model, receipt_id, replies("BALANCE SUBTOTAL", "BALANCE TOTAL", gift=False))
        yield manager, receipt_id, good, bad
    finally:
        manager.close()


def row_of(manager, receipt_id):
    with manager.store.connection() as db:
        return dict(db.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone())


def test_the_earlier_extraction_is_listed_with_its_total_and_the_recorded_one_is_marked(twice):
    manager, receipt_id, good, bad = twice
    found = manager.ledger.earlier_extractions(receipt_id)
    assert [(entry["run_id"], entry["recorded"], entry["restorable"]) for entry in found] == [(bad["id"], True, True), (good["id"], False, True)]
    assert [entry["total"]["minor"] for entry in found] == [1461, 5461]


def test_restoring_records_the_earlier_extraction_again_keeps_corrections_and_waits_for_confirm(twice):
    manager, receipt_id, good, bad = twice
    assert (row_of(manager, receipt_id)["subtotal_minor"], row_of(manager, receipt_id)["extraction_run_id"]) == (1264, bad["id"])
    record = manager.ledger.restore_extraction(receipt_id, good["id"])
    row = row_of(manager, receipt_id)
    # The earlier extraction's values, its gift card counted, and the tax you corrected still on top.
    assert (row["subtotal_minor"], row["tax_minor"], row["printed_total_minor"], row["total_minor"]) == (5264, 198, 5461, 1461)
    assert row["extraction_run_id"] == good["id"] and (row["review_status"], row["review_source"]) == ("needs_review", None)
    assert any(issue.startswith("Restored the extraction of") for issue in record["issues"])
    assert [entry["description"] for entry in record["items"]] == ["KS ORG BROCCOLI", "SILK ORG ALMOND"]
    with manager.store.connection() as db:
        [event] = db.execute("SELECT previous_status,new_status,note FROM review_events WHERE record_type='receipt' AND record_id=? "
                             "AND note LIKE 'Restored%'", (receipt_id,)).fetchall()
    assert (event["previous_status"], event["new_status"]) == ("needs_review", "needs_review")
    # Now the restored run is the recorded one, and the later one can be restored back.
    found = {entry["run_id"]: entry for entry in manager.ledger.earlier_extractions(receipt_id)}
    assert found[good["id"]]["recorded"] and not found[bad["id"]]["recorded"]
    assert_ledger_healthy(manager.store)


def test_restore_is_refused_for_the_recorded_run_a_confirmed_record_and_a_run_of_another_document(twice):
    manager, receipt_id, good, bad = twice
    before = row_of(manager, receipt_id)
    for run_id, message in ((bad["id"], "the one recorded now"), ("not-a-run", "isn't one of this document version's")):
        with pytest.raises(ValueError, match=message):
            manager.ledger.restore_extraction(receipt_id, run_id)
    manager.ledger.review("receipt", receipt_id, "verified")
    with pytest.raises(ValueError, match="This record is confirmed"):
        manager.ledger.restore_extraction(receipt_id, good["id"])
    assert row_of(manager, receipt_id) == {**before, **{key: row_of(manager, receipt_id)[key] for key in ("review_status", "review_source", "updated_at")}}


# The card charged what was left after the shop card: 14.61.
STATEMENT = ["SYNTH CARD", "ACCOUNT ENDING 4242", "STATEMENT PERIOD 2026-10-01 TO 2026-10-31", "STATEMENT CURRENCY USD",
             "PREVIOUS BALANCE 0.00", "NEW BALANCE 14.61", "10/03 SYNTH WAREHOUSE -14.61"]


def links(manager, receipt_id):
    with manager.store.connection() as db:
        return [row[0] for row in db.execute("SELECT t.amount_minor FROM transaction_receipt_links l JOIN transactions t ON t.id=l.transaction_id "
                                             "WHERE l.receipt_id=? AND l.review_status<>'rejected'", (receipt_id,))]


def test_restore_matches_the_charge_again_that_a_later_reading_unmatched(tmp_path, local_model):
    """The match to the card charge goes when a bad reading changes the total, and comes back when the good extraction is restored."""
    manager = library(tmp_path, local_model)
    try:
        _, _, good = record_document(manager, local_model, "warehouse.png", LINES, replies("SUBTOTAL 52.64", "TOTAL 54.61"))
        receipt_id = good["publication"]["id"]
        _, _, statement = record_document(manager, local_model, "card.png", STATEMENT, card_replies(STATEMENT))
        manager.ledger.review("statement", statement["publication"]["id"], "verified")
        manager.reconciler.reconcile_statement(statement["publication"]["id"])
        assert links(manager, receipt_id) == [-1461]
        read_again_of(manager, local_model, receipt_id, replies("BALANCE SUBTOTAL", "TOTAL 54.61", gift=False))
        assert links(manager, receipt_id) == []  # 54.61 counted with no gift card no longer fits the 14.61 charge.
        manager.restore_extraction(receipt_id, good["id"])
        assert links(manager, receipt_id) == [-1461]
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_a_result_in_a_shape_this_version_cant_record_is_refused_and_nothing_changes(twice):
    manager, receipt_id, good, _ = twice
    with manager.store.connection() as db:
        result = json.loads(db.execute("SELECT result_json FROM extraction_runs WHERE id=?", (good["id"],)).fetchone()[0])
        del result["normalized"]["items"]
        db.execute("UPDATE extraction_runs SET result_json=? WHERE id=?", (json.dumps(result), good["id"]))
    before = row_of(manager, receipt_id)
    with pytest.raises(ValueError, match="older version of the app"):
        manager.ledger.restore_extraction(receipt_id, good["id"])
    assert row_of(manager, receipt_id) == before
    with manager.store.connection() as db:
        assert db.execute("SELECT count(*) FROM review_events WHERE note LIKE 'Restored%'").fetchone()[0] == 0


def seed_twice(manager, model):
    """The browser's library: the receipt recorded from the good extraction, then Extract again recording the bad one."""
    doc, _, good = record_document(manager, model, "warehouse.png", LINES, replies("SUBTOTAL 52.64", "TOTAL 54.61"))
    read_again_of(manager, model, good["publication"]["id"], replies("BALANCE SUBTOTAL", "BALANCE TOTAL", gift=False))
    return {"restore_doc": doc["id"]}


@browser_test
def test_history_lists_earlier_extractions_and_restore_brings_one_back(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with document_server(tmp_path, TOKEN, seed=seed_twice) as (base, ids, _), playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        failures = watch_errors(page)
        page.goto(f"{base}/#token={TOKEN}")
        page.wait_for_load_state("networkidle")
        open_document(page, base, ids["restore_doc"])
        expect(page.locator("#doc2-panel-record tfoot")).to_contain_text("12.64")
        page.locator("#doc2-tab-history").click()
        runs = page.locator(".doc2-extractions li")
        expect(runs).to_have_count(2)
        expect(runs.nth(0)).to_contain_text("recorded now")
        expect(runs.nth(1)).to_contain_text("54.61")
        runs.nth(1).get_by_role("button", name=re.compile("^Restore the extraction")).click()
        expect(page.locator("#confirm-dialog")).to_be_visible()
        page.locator("#confirm-accept").click()
        expect(page.locator("body")).to_contain_text("Earlier extraction restored")
        page.locator("#doc2-tab-record").click()
        foot = page.locator("#doc2-panel-record tfoot")
        expect(foot).to_contain_text("52.64")
        expect(foot.locator("tr.receipt-gift-card")).to_contain_text("−40.00")
        expect(foot.locator("tr.receipt-paid")).to_contain_text("14.61")
        browser.close()
        assert failures == []
