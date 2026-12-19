"""Accounts that wait for Confirm, and the upgrade that sorts existing ones (specs/statement-accounts, FR-01 – FR-03, FR-07, FR-08).

SC-04 and SC-07 (and the ledger/API side of SC-02 and SC-03) at the ledger and API level. Journey J1 and SC-06 come last: Record of S
through the service, its account waiting for Confirm, Undo, and a re-read that moves the statement. The accounts that wait in the SC-04
tests are made through `publish_statement(origin='record')`, which is what Record calls. Everything is synthetic and lives under tmp_path.
"""

from datetime import date
import hashlib
import json
import sqlite3

import pytest

from conftest import documents_by_name, inbox_scan
from home_manager.app.family_sync import FamilyFolder
from home_manager.core.jobs import Work
from home_manager.documents.extraction import ExtractionService
from home_manager.documents.pdf_reader import read_result
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.documents.receipt_service import ReceiptService
from home_manager.finance.family_routing import apply_delivery, member_facts
from home_manager.finance.forecast import Assets, baseline
from home_manager.finance.investments import AccountInput, Investments
from home_manager.finance.ledger import CONFIRMED, Ledger
from home_manager.finance.tools import FinanceTools, PeriodInput, scope_of
from home_manager.library import storage
from home_manager.library.storage import Store
import pdf_import_fixtures as fx  # noqa: F401  (keeps the shared fixture path on sys.path, as the other PDF test files do)
import statement_account_fixtures as sf
from receipt_review_fixtures import rewind_receipt_review
from test_pdf_imports import env, no_network  # noqa: F401  (the API environment of PDF import, and the autouse C-net guard)
from test_statement_rebuild import Recorded, bank_replies, s_replies

CSV = b"Date,Description,Amount\n2026-09-04,SYNTH BAKERY,-6.25\n2026-09-05,SYNTH PAYROLL,2000.00\n"
MIGRATION = next(path for number, path in storage.MIGRATIONS if number == 73)  # 073_statement_accounts.sql


def statement(last_four="3456", rows=((("2026-09-03"), "SYNTH COFFEE SHOP", -450),), closing=100000):
    """A bank statement for SYNTH BANK …last_four, as Record hands it to the ledger."""
    return {"statement_type": "bank", "institution": "SYNTH BANK", "last_four": last_four, "currency": "USD", "period_start": "2026-09-01",
            "period_end": "2026-09-30", "opening_balance_minor": 0, "closing_balance_minor": closing, "summary": {}, "issues": [],
            "locator": {"line_ids": ["page-1-line-1"]},
            "transactions": [{"posted_date": day, "description": text, "amount_minor": amount, "currency": "USD", "locator": {"line_ids": ["page-1-line-2"]}}
                             for day, text, amount in rows]}


def source_of(doc, key="extraction:test"):
    return {"document_id": doc["id"], "blob_hash": doc["current_hash"], "source_key": key, "run_id": "test"}


def waiting(env_, last_four="3456", name=None, status="proposed", **changes):
    """An account Record made: publish a statement the way Record will (origin 'record'), into a document of its own."""
    name = name or f"record-{last_four}.pdf"
    doc = env_.add(name, sf.s2_pages() if last_four != "3456" else sf.w_pages(), read=False)
    published = env_.manager.ledger.publish_statement(statement(last_four, **changes), source_of(doc), status, origin="record")
    return published["account_id"], published["id"], doc


# --- C-visible / C-hidden ----------------------------------------------------------------------------------------------------

def surfaces(env_, account_id, last_four="3456"):
    """Whether each FR-02 surface lists the account: the API list, get_accounts (the assistant, the Add transaction and Import pickers,
    Transactions and Month), Today's cash and Forecast, Spending's coverage, PDF import's last-four preselection and the investment link list."""
    tools, ledger = FinanceTools(env_.store), env_.manager.ledger
    scope, params = scope_of("2026-09-01", "2026-09-30", None)
    with env_.store.connection() as db:
        match = ledger.account_match(db, {last_four: 1}, "USD")
    investments = Investments(env_.store)
    probe = investments.add(AccountInput(name="Probe", kind="hysa", currency="USD", value="1", as_of="2026-06-30"))
    try:
        linkable = [option["id"] for option in probe["linkable_accounts"]]
    finally:
        with env_.store.connection() as db:
            db.execute("DELETE FROM investment_valuations WHERE account_id=?", (probe["id"],))
            db.execute("DELETE FROM investment_accounts WHERE id=?", (probe["id"],))
    return {"api": account_id in [row["id"] for row in env_.client.get("/api/finance/accounts").json()],
            "get_accounts": account_id in [row["id"] for row in tools.get_accounts()["accounts"]],
            "today": account_id in [row["account_id"] for row in baseline(tools, Assets(env_.store), 3, "USD", date(2026, 10, 15))["balances"]],
            "coverage": account_id in [row["account_id"] for row in tools._coverage(scope, params)],
            "preselection": bool(match) and match["account_id"] == account_id,
            "investment_links": account_id in linkable}


def c_visible(env_, account_id, last_four="3456"):
    shown = surfaces(env_, account_id, last_four)
    assert all(shown.values()), shown


def c_hidden(env_, account_id, last_four="3456"):
    shown = surfaces(env_, account_id, last_four)
    assert not any(shown.values()), shown


def origin_of(env_, account_id):
    return env_.sql("SELECT origin FROM accounts WHERE id=?", account_id)[0][0]


# --- FR-01, FR-02: an account Record makes is hidden; one you make is confirmed ---------------------------------------------

def test_sc04_an_account_you_make_is_confirmed_at_once_and_one_record_makes_waits(env):
    made = env.client.post("/api/finance/accounts", json={"institution": "SYNTH BANK", "account_type": "checking", "currency": "USD", "last_four": "1111"})
    assert made.status_code == 201 and made.json()["origin"] == "user"
    account, statement_id, _ = waiting(env, "3456")
    assert origin_of(env, account) == "record"
    c_hidden(env, account)
    assert [row["id"] for row in env.client.get("/api/finance/accounts").json()] == [made.json()["id"]]
    [row] = env.client.get("/api/finance/accounts/waiting").json()
    assert (row["id"], row["statement_id"], row["account_last_four"]) == (account, statement_id, "3456")
    # Add transaction's pickers don't offer it; a crafted request into it is refused, and nothing is written.
    before = env.counts()
    with pytest.raises(ValueError, match="waits for you to confirm its statement"):
        env.manager.ledger.add_manual_transaction(account, "2026-09-10", "SYNTH LUNCH", "5.00", "out")
    assert env.counts() == before


def test_sc04_adding_the_account_by_hand_confirms_the_one_that_waits(env):
    account, _, _ = waiting(env, "3456")
    c_hidden(env, account)
    for institution in ("SYNTH BANK", "synth bank"):  # The same identity, whatever the case.
        again = env.client.post("/api/finance/accounts", json={"institution": institution, "account_type": "checking", "currency": "USD", "last_four": "3456"})
        assert again.status_code == 201 and again.json()["id"] == account
    assert origin_of(env, account) == "user"
    c_visible(env, account)
    assert env.client.get("/api/finance/accounts/waiting").json() == []


def test_sc04_a_second_record_into_the_account_still_finds_it(env):
    account, first, _ = waiting(env, "3456")
    doc = env.add("again.pdf", sf.c_pages(), read=False)
    again = env.manager.ledger.publish_statement(statement("3456", closing=200000), source_of(doc, "extraction:again"), "proposed", origin="record")
    assert again["account_id"] == account and again["id"] != first  # find_account still sees an account that waits.
    assert env.sql("SELECT count(*) FROM accounts")[0][0] == 1
    c_hidden(env, account)  # Finding it again doesn't confirm it.


# --- FR-03, FR-07 (SC-02, SC-03 at the ledger and API level) ---------------------------------------------------------------

def test_sc04_sc02_sc03_confirming_a_statement_confirms_its_account_and_undo_takes_it_back(env):
    account, statement_id, _ = waiting(env)
    c_hidden(env, account)
    review = f"/api/finance/records/statement/{statement_id}/review"
    assert env.client.post(review, json={"status": "verified"}).status_code == 200
    assert env.sql("SELECT review_status,review_source FROM statements WHERE id=?", statement_id) == [("verified", "user")]
    c_visible(env, account)  # In the same state the Confirm response reports, with no other step.
    assert env.client.get(f"/api/finance/records/statement/{statement_id}").json()["account_confirmed"] is True
    # The toast's Undo sends needs_review: nothing else confirmed the account, so it is unconfirmed again.
    assert env.client.post(review, json={"status": "needs_review"}).status_code == 200
    c_hidden(env, account)
    assert env.client.get(f"/api/finance/records/statement/{statement_id}").json()["account_confirmed"] is False
    assert [row["id"] for row in env.client.get("/api/finance/accounts/waiting").json()] == [account]
    # Both decisions are in review history as before, and no stored decision was rewritten by the account.
    assert [(row["previous_status"], row["new_status"]) for row in env.manager.ledger.review_history("statement", statement_id)] == [
        ("proposed", "verified"), ("verified", "needs_review")]


def test_sc04_undo_keeps_the_account_when_something_else_confirmed_it(env):
    account, statement_id, _ = waiting(env)
    other = env.add("other.pdf", sf.c_pages(), read=False)
    second = env.manager.ledger.publish_statement(statement("3456", closing=300000), source_of(other, "extraction:second"), "proposed", origin="record")
    review = lambda record, status: env.client.post(f"/api/finance/records/statement/{record}/review", json={"status": status})  # noqa: E731
    assert review(statement_id, "verified").status_code == 200 and review(second["id"], "verified").status_code == 200
    assert review(statement_id, "needs_review").status_code == 200
    c_visible(env, account)  # The other statement you confirmed still confirms it.


def test_sc04_rejecting_a_statement_does_not_confirm_its_account(env):
    account, statement_id, _ = waiting(env)
    assert env.client.post(f"/api/finance/records/statement/{statement_id}/review", json={"status": "rejected"}).status_code == 200
    c_hidden(env, account)
    assert [row["id"] for row in env.client.get("/api/finance/accounts/waiting").json()] == [account]


def test_sc04_reconciling_its_statement_confirms_the_account(env):
    account, statement_id, _ = waiting(env)
    c_hidden(env, account)
    assert env.client.post(f"/api/finance/statements/{statement_id}/reconcile").status_code == 200
    assert env.sql("SELECT reconciliation FROM statements WHERE id=?", statement_id) == [("reconciled",)]
    c_visible(env, account)


def test_sc04_a_csv_import_into_the_account_confirms_it(env):
    account, _, _ = waiting(env)
    c_hidden(env, account)
    doc = env.add("export.csv", CSV, read=False)
    first = env.run(doc, account_id=account)  # The Import dialog doesn't offer the account; the API takes its id.
    assert first.status_code == 201 and first.json()["inserted"] == 2, first.text
    c_visible(env, account)


def test_sc04_a_pdf_import_into_the_account_confirms_it(env):
    account, _, _ = waiting(env)
    c_hidden(env, account)
    doc = env.add("s.pdf", sf.s_pages())
    imported = env.ok_import(doc, account_id=account, year=2026)
    assert imported["inserted"] == 5, imported
    c_visible(env, account)


def test_sc04_a_family_delivery_makes_a_confirmed_account(env, tmp_path):
    document = b"a statement the family confirmed"
    delivery = {"key": "family-key-9", "action": "record", "record_type": "statement", "record": statement("9999"), "name": "SYNTH BANK statement",
                "blob_hash": hashlib.sha256(document).hexdigest()}
    person = Store(tmp_path / "person")
    try:
        result = apply_delivery(person, delivery, document)
        ledger = Ledger(person)
        [account] = ledger.accounts()
        assert (account["account_last_four"], account["origin"]) == ("9999", "family") and ledger.waiting_accounts() == []
        with person.connection() as db:
            assert db.execute("SELECT review_status FROM statements WHERE id=?", (result["record"][1],)).fetchone()[0] == "verified"
    finally:
        person.close()


def test_sc04_the_family_view_does_not_count_an_account_that_waits(tmp_path):
    """member_facts and _joint_accounts read each member's copy: an account waiting for Confirm offers nothing and owns no shared identity."""
    stores = {name: Store(tmp_path / name) for name in ("mom", "dad")}
    try:
        ledgers = {name: Ledger(store) for name, store in stores.items()}
        with stores["mom"].connection() as db:
            ledgers["mom"].account_in(db, "SYNTH BANK", "checking", "USD", last_four="3456", origin="record")
        with stores["dad"].connection() as db:
            dad = ledgers["dad"].account_in(db, "SYNTH BANK", "checking", "USD", last_four="3456")["id"]
            db.execute("INSERT INTO transactions(account_id,posted_date,description_raw,amount_minor,currency,transaction_type,origin,review_status,source_fingerprint,"
                       "created_at,updated_at) VALUES(?,'2026-09-03','SYNTH COFFEE',-450,'USD','purchase','manual','verified','f1','t','t')", (dad,))
        members = [({"member_id": name}, stores[name]) for name in ("mom", "dad")]
        facts = member_facts(members)
        assert facts["mom"]["accounts"] == [] and [row["last_four"] for row in facts["dad"]["accounts"]] == ["3456"]
        present, names = [{"member_id": "mom"}, {"member_id": "dad"}], {"mom": "Mom", "dad": "Dad"}
        with stores["mom"].connection() as mom_db, stores["dad"].connection() as dad_db:
            connections = {"mom": mom_db, "dad": dad_db}
            # Mom is listed first, but her account waits: it owns nothing, so Dad's real transactions are not rejected as a copy.
            assert FamilyFolder._joint_accounts(present, connections, names) == []
            assert dad_db.execute("SELECT review_status FROM transactions").fetchone()[0] == "verified"
        with stores["mom"].connection() as db:
            ledgers["mom"].account_in(db, "SYNTH BANK", "checking", "USD", last_four="3456")  # Adding it by hand confirms it.
        assert [row["last_four"] for row in member_facts(members)["mom"]["accounts"]] == ["3456"]
        with stores["mom"].connection() as mom_db, stores["dad"].connection() as dad_db:
            [joint] = FamilyFolder._joint_accounts(present, {"mom": mom_db, "dad": dad_db}, names)
            assert (joint["counted_for"], joint["also_recorded_by"]) == ("Mom", ["Dad"])
            assert dad_db.execute("SELECT review_status FROM transactions").fetchone()[0] == "rejected"
    finally:
        for store in stores.values():
            store.close()


# --- FR-08, SC-07: the upgrade ------------------------------------------------------------------------------------------------

def references_to(db, parent, row_id):
    """C-orphans: every row in any table whose foreign key to `parent` holds `row_id`, from sqlite_master and pragma_foreign_key_list at run time."""
    found = []
    for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        for key in db.execute(f"PRAGMA foreign_key_list({table})").fetchall():
            if key[2] == parent:
                found += [(table, key[3], row[0]) for row in db.execute(f'SELECT rowid FROM "{table}" WHERE "{key[3]}"=?', (row_id,))]
    return found


class Old:
    """A library the previous release left: built through the public paths at the current schema, then taken back to version 072."""

    def __init__(self, root):
        self.root = root
        self.store = Store(root)
        inbox_scan(self.store, {"a.pdf": b"statement a", "b1.pdf": b"statement b first", "b2.pdf": b"statement b moved", "c.csv": CSV,
                                "c.pdf": b"statement c", "e.pdf": b"statement e", "f.pdf": b"statement f", "g.pdf": b"statement g"})
        self.docs = documents_by_name(self.store)
        self.ledger = Ledger(self.store)
        self.ids = {}

    def publish(self, key, last_four, document, status="proposed", institution="SYNTH BANK"):
        record = {**statement(last_four), "institution": institution}
        published = self.ledger.publish_statement(record, source_of(self.docs[document], f"extraction:{key}"), status)
        self.ids[key] = published["account_id"]
        self.ids[f"{key}-statement"] = published["id"]
        return published

    def build(self):
        # (a) only an automatically checked statement: verified, automatic, reconciliation awaiting.
        self.publish("a", "1111", "a.pdf", "verified")
        # (b) an account a re-read left empty: the statement moved to another last four, and the run still names the old account.
        old = self.publish("b", "2222", "b1.pdf")
        moved = self.ledger.publish_statement(statement("2223"), source_of(self.docs["b1.pdf"], "extraction:b"), "proposed")
        assert moved["id"] == old["id"] and moved["account_id"] != old["account_id"]
        self.ids["b-moved"] = moved["account_id"]
        with self.store.connection() as db:
            assert db.execute("SELECT count(*) FROM statements WHERE account_id=?", (self.ids["b"],)).fetchone()[0] == 0
            db.execute("INSERT INTO parse_runs(id,blob_hash,parser_version,options_json,status,created_at,updated_at) VALUES('p1',?,'v','{}','succeeded','t','t')",
                       (self.docs["b1.pdf"]["current_hash"],))
            db.execute("INSERT INTO extraction_runs(id,document_id,parse_run_id,config_json,prompt_version,status,created_at,updated_at,publication_json) "
                       "VALUES('r1',?,'p1','{}','v','succeeded','t','t',?)",
                       (self.docs["b1.pdf"]["id"], json.dumps({"record_type": "statement", "id": old["id"], "status": "published", "account_id": self.ids["b"]})))
            # What hangs off it: a rule, a tax rule, a recurring payment and an investment link, all of which the removal has to let go of.
            db.execute("INSERT INTO category_rules(pattern,category,account_id,created_at,updated_at) VALUES('SYNTH','dining',?, 't','t')", (self.ids["b"],))
            db.execute("INSERT INTO tax_rules(pattern,account_id,kind,line,created_at,updated_at) VALUES('SYNTH',?,'tax_payment','x','t','t')", (self.ids["b"],))
            db.execute("INSERT INTO merchants(canonical_name,normalized_name,created_at,updated_at) VALUES('SYNTH GYM','synth gym','t','t')")
            db.execute("INSERT INTO recurring_obligations(merchant_id,account_id,obligation_type,expected_amount_minor,currency,frequency,status,confidence_source,"
                       "created_at,updated_at) VALUES((SELECT id FROM merchants WHERE normalized_name='synth gym'),?,'subscription',1000,'USD','monthly','verified','user','t','t')",
                       (self.ids["b"],))
        Investments(self.store).add(AccountInput(name="Linked", kind="hysa", currency="USD", value="1", as_of="2026-06-30", ledger_account_id=self.ids["b"]))
        # (c) an account with a statement and a CSV import.
        self.publish("c", "3333", "c.pdf", "verified")
        assert self.ledger.import_transactions(self.docs["c.csv"]["id"], self.ids["c"])["inserted"] == 2
        # (d) an account made by hand.
        self.ids["d"] = self.ledger.create_account("SYNTH BANK", "checking", "USD", last_four="4444")["id"]
        # (e) a statement you confirmed, (f) one that was reconciled.
        self.publish("e", "5555", "e.pdf")
        self.ledger.review("statement", self.ids["e-statement"], "verified")
        self.publish("f", "6666", "f.pdf", "verified")
        with self.store.connection() as db:
            db.execute("UPDATE statements SET reconciliation='reconciled' WHERE id=?", (self.ids["f-statement"],))
        # (g) a statement a family delivery published.
        self.publish("g", "7777", "g.pdf", "verified")
        with self.store.connection() as db:
            db.execute("UPDATE financial_evidence_links SET source_key='family:g' WHERE record_type='statement' AND record_id=?", (self.ids["g-statement"],))
        self.take_back()

    def take_back(self):
        """The previous release's schema: no origin column, version 072. The statements written above are what the old code left."""
        self.store.close()
        db = sqlite3.connect(self.root / "inventory.sqlite3")
        try:
            rewind_receipt_review(db)
            db.execute("ALTER TABLE accounts DROP COLUMN origin")
            # What 075 added (receipt tax codes), so opening the library runs that step again on a real 072 shape.
            db.execute("DROP TABLE receipt_tax_lines")
            db.execute("ALTER TABLE receipts DROP COLUMN tax_source")
            db.execute("ALTER TABLE receipt_items DROP COLUMN tax_code")
            # And what 076 added (order discounts and order numbers).
            db.execute("ALTER TABLE receipts DROP COLUMN discount_minor")
            db.execute("ALTER TABLE receipts DROP COLUMN order_number")
            # And what 081 added (dining receipts: one category, the worked-out tip, the categories a kind change replaced).
            db.execute("ALTER TABLE receipts DROP COLUMN one_category")
            db.execute("ALTER TABLE receipts DROP COLUMN tip_worked_out_json")
            db.execute("ALTER TABLE record_corrections DROP COLUMN item_categories_json")
            # And what 083 added (lines you add: the two indexes, then the columns), so opening the library runs that step again too.
            db.execute("DROP INDEX receipt_items_added")
            db.execute("DROP INDEX income_lines_added")
            db.execute("ALTER TABLE receipt_items DROP COLUMN added_key")
            db.execute("ALTER TABLE income_lines DROP COLUMN added_key")
            db.execute("ALTER TABLE receipts DROP COLUMN total_from_lines")
            # And what 085 added (the price text on an investment valuation), so opening the library runs that step again too.
            db.execute("ALTER TABLE investment_valuations DROP COLUMN price_text")
            # And what 086 added (an item's Paid you set).
            db.execute("ALTER TABLE receipt_items DROP COLUMN paid_minor")
            # Rewind 087 before opening the old schema again.
            db.execute("ALTER TABLE receipts DROP COLUMN tax_legend_json")
            db.execute("ALTER TABLE receipts DROP COLUMN read_tax_source")
            db.execute("ALTER TABLE receipt_items DROP COLUMN read_taxed")
            db.execute("PRAGMA user_version=72")
            db.commit()
        finally:
            db.close()

    def snapshot(self):
        db = sqlite3.connect(self.root / "inventory.sqlite3")
        try:
            names = [row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            return {name: db.execute(f'SELECT * FROM "{name}" ORDER BY 1').fetchall() for name in names} | {"user_version": db.execute("PRAGMA user_version").fetchone()[0]}
        finally:
            db.close()


def test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing(tmp_path):
    old = Old(tmp_path / "managed")
    old.build()
    assert "origin" not in {row[1] for row in sqlite3.connect(tmp_path / "managed" / "inventory.sqlite3").execute("PRAGMA table_info(accounts)")}
    ids = old.ids
    store = Store(tmp_path / "managed")  # Opening the library applies 073.
    try:
        ledger = Ledger(store)
        with store.connection() as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == storage.MIGRATIONS[-1][0] and db.execute("PRAGMA foreign_key_check").fetchall() == []  # 073 and every later step.
            origins = {row["id"]: row["origin"] for row in db.execute("SELECT id,origin FROM accounts")}
            # (b) is gone, with everything that named only it, and nothing refers to it.
            assert ids["b"] not in origins and references_to(db, "accounts", ids["b"]) == []
            assert db.execute("SELECT count(*) FROM category_rules").fetchone()[0] == 0 and db.execute("SELECT count(*) FROM tax_rules").fetchone()[0] == 0
            assert db.execute("SELECT account_id FROM recurring_obligations").fetchall()[0][0] is None  # The payment stays, unlinked.
            assert db.execute("SELECT ledger_account_id FROM investment_accounts").fetchone()[0] is None
            # The account its statement moved to is an ordinary one that waits.
            assert origins[ids["b-moved"]] == "record"
            assert {key: origins[ids[key]] for key in "acdefg"} == {"a": "record", "c": "record", "d": "user", "e": "record", "f": "record", "g": "family"}
            confirmed = {row["id"] for row in db.execute(f"SELECT a.id FROM accounts a WHERE {CONFIRMED}")}
        assert confirmed == {ids[key] for key in "cdefg"}
        assert {account["id"] for account in ledger.accounts()} == confirmed
        assert {account["id"] for account in ledger.waiting_accounts()} == {ids["a"], ids["b-moved"]}
        # No stored decision was rewritten: (a)'s statement is still verified and automatic, which Confirm still offers (P4).
        with store.connection() as db:
            assert tuple(db.execute("SELECT review_status,review_source FROM statements WHERE id=?", (ids["a-statement"],)).fetchone()) == ("verified", "automatic")
        # The statement of an account that waits says so.
        assert ledger.record("statement", ids["a-statement"])["account_confirmed"] is False
        assert ledger.record("statement", ids["e-statement"])["account_confirmed"] is True
    finally:
        store.close()
    after_first = old.snapshot()
    # Run the part after the marker again: the rows are equal, table by table.
    script = MIGRATION.read_text()
    assert script.count("-- sort:") == 1
    db = sqlite3.connect(tmp_path / "managed" / "inventory.sqlite3")
    try:
        # Without its last line, which records version 73: a later step has moved the version on.
        db.executescript("BEGIN IMMEDIATE;\n" + script.split("-- sort:", 1)[1].split("\n", 1)[1].replace("PRAGMA user_version=73;", ""))
        db.commit()
    finally:
        db.close()
    assert old.snapshot() == after_first
    # Opening the library again is no upgrade at all.
    Store(tmp_path / "managed").close()
    assert old.snapshot() == after_first


def test_sc07_a_new_library_has_the_origin_column_and_only_three_origins(tmp_path):
    store = Store(tmp_path / "managed")
    try:
        ledger = Ledger(store)
        with store.connection() as db:
            assert ledger.account_in(db, "SYNTH BANK", "checking", "USD", last_four="1234")["origin"] == "user"
            for origin in ("record", "family"):
                assert ledger.account_in(db, "SYNTH BANK", "savings", "USD", last_four="1234", origin=origin)["origin"] == origin
                db.execute("DELETE FROM accounts WHERE account_type='savings'")
            with pytest.raises(ValueError, match="Unknown account origin"):
                ledger.account_in(db, "SYNTH BANK", "loan", "USD", origin="model")
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("UPDATE accounts SET origin='model'")
    finally:
        store.close()


# === Journey J1 and SC-06: Record of S, Confirm, Undo and a re-read that moves the statement =====================================

ACCOUNT_NOTE = "New account: SYNTH BANK Savings 3456 — added to Accounts when you confirm this statement."
TABLES = ("accounts", "statements", "transactions", "financial_evidence_links", "review_events", "category_rules", "transaction_imports")


def recorded_s(env_, model, name="s.pdf", pages=None):
    """A synthetic PDF captured and read by the real reader, ready for Record through the service (the model is the `local_model` stub)."""
    doc = env_.add(name, pages or sf.s_pages())
    service = ReceiptService(env_.store)
    parse_id = env_.reading(doc)
    return Recorded(env_.store, service, doc, parse_id, sf.reading_lines(read_result(service.get(parse_id)["result"])), model)


def moved(lines):
    """S's summary as a re-read that takes the statement to …7890: the model gives that reference, citing a printed number that
    ends in it (s1's PPD ID). Digits printed nowhere it cites are never kept (`core/identifiers.last_four`), and the same document
    version has only S's account number line, so S2's own stub cannot be used."""
    line = "SYNTH ACCTVERIFY PPD ID 1234567890 0.36"
    return {**sf.s_summary(lines), "account_reference": sf.proposed(lines, "7890", line, "PPD ID 1234567890")}


def attempt(recorded, replies):
    """Record again without asserting the run succeeded; returns the extraction run."""
    recorded.model["by_schema"] = replies(recorded.lines)
    config = ReasoningConfig(base_url=recorded.model["config"].base_url, model="synthetic-reasoning")
    run_id, _ = ExtractionService(recorded.store, recorded.service).enqueue(recorded.doc["id"], recorded.parse_id, config, force=True, home_currency="USD")
    ExtractionService(recorded.store, recorded.service).run(run_id, Work.detached())
    return ExtractionService(recorded.store, recorded.service).get(run_id)


def snapshot(env_):
    return {table: env_.sql(f'SELECT * FROM "{table}" ORDER BY 1') for table in TABLES}


def amounts(env_, statement_id):
    return [row[0] for row in env_.sql("SELECT amount_minor FROM transactions WHERE statement_id=? ORDER BY id", statement_id)]


def september(env_):
    """What September 2026 counts for: money in and spending, summed over currencies (FinanceTools, as the API)."""
    tools, period = FinanceTools(env_.store), PeriodInput(start="2026-09-01", end="2026-09-30")
    return (sum(row["inflow"]["minor"] for row in tools.calculate_cashflow(period)["by_currency"]),
            sum(row["net_spending"]["minor"] for row in tools.get_spending(period)["by_currency"]))


def review(env_, statement_id, status):
    response = env_.client.post(f"/api/finance/records/statement/{statement_id}/review", json={"status": status})
    assert response.status_code == 200, response.text
    return response.json()


def shown(env_, statement_id):
    return env_.client.get(f"/api/finance/records/statement/{statement_id}").json()


def test_journey_j1_a_statements_account_waits_for_confirm_and_a_re_read_moves_it(env, local_model):
    recorded = recorded_s(env, local_model)
    files = env.files()
    # 1 (SC-01): the account exists but waits, and so does the statement, though the rows it records reconcile.
    record = recorded.run(s_replies())
    statement_id = record["id"]
    [(account_id, name, kind, origin)] = env.sql("SELECT id,display_name,account_type,origin FROM accounts")
    assert (name, kind, origin) == ("SYNTH BANK Savings 3456", "savings", "record")
    c_hidden(env, account_id)
    assert (record["review_status"], record["issues"]) == ("proposed", [])
    assert recorded.extraction["publication"]["review_status"] == "proposed"
    view = shown(env, statement_id)  # Confirm and Reject are what a proposed record offers; the account's note is under it.
    assert (view["review_status"], view["account_confirmed"], view["account_note"]) == ("proposed", False, ACCOUNT_NOTE)
    assert amounts(env, statement_id) == sf.S_AMOUNTS == [36, 2, -38, 150000, -50000]
    assert september(env) == (0, 0)  # Its rows count for nothing until the statement is confirmed and reconciled.
    # 2 (SC-02): Confirm confirms the account at once.
    assert review(env, statement_id, "verified")["review_status"] == "verified"
    assert env.sql("SELECT review_status,review_source FROM statements WHERE id=?", statement_id) == [("verified", "user")]
    c_visible(env, account_id)
    assert "account_note" not in shown(env, statement_id) and shown(env, statement_id)["account_confirmed"] is True
    # 3 (SC-03, FR-07): Undo (the toast's body) puts everything back: the account waits again, and so do the rows the Confirm cascaded (P15).
    review(env, statement_id, "needs_review")
    c_hidden(env, account_id)
    assert env.sql("SELECT review_status,review_source FROM transactions WHERE statement_id=?", statement_id) == [("needs_review", None)] * 5
    assert shown(env, statement_id)["account_note"] == ACCOUNT_NOTE
    # 4 (SC-05, FR-06): a re-read that moves the statement removes the account it leaves, in the same transaction.
    before = snapshot(env)
    with env.store.connection() as db:
        db.execute("CREATE TRIGGER fault BEFORE DELETE ON accounts BEGIN SELECT RAISE(ABORT,'injected fault'); END")
    failed = attempt(recorded, bank_replies(moved, sf.s_bad_rows))
    assert failed["status"] == "failed" and failed["publication"] is None, failed
    assert snapshot(env) == before  # The account, the statement and its rows are as after step 3.
    with env.store.connection() as db:
        db.execute("DROP TRIGGER fault")
    record = recorded.run(bank_replies(moved, sf.s_bad_rows), force=True)
    [(moved_id, name, origin)] = env.sql("SELECT id,display_name,origin FROM accounts")
    assert (name, origin) == ("SYNTH BANK Savings 7890", "record") and moved_id != account_id
    c_hidden(env, moved_id, "7890")
    with env.store.connection() as db:
        assert sf.orphans(db, account_id) == []  # C-orphans: nothing names …3456 any more.
    assert env.sql("SELECT count(*) FROM statements") == [(1,)] and record["id"] == statement_id and record["review_status"] == "proposed"
    assert amounts(env, statement_id) == [36, 2, -38, 150000, -50000]  # From the rebuild, not the S-bad stub.
    assert env.sql("SELECT count(DISTINCT account_id) FROM transactions") == [(1,)] and env.sql("SELECT account_id FROM statements") == [(moved_id,)]
    assert env.files() == files  # C-docs: the documents are untouched.


def test_journey_j1_a_a_re_read_of_a_statement_you_confirmed_keeps_it_as_you_reviewed_it(env, local_model):
    """SC-06 (E2): the re-read is `kept_reviewed`: one account, …3456, with its statement and rows, and no …7890 account (P16)."""
    recorded = recorded_s(env, local_model)
    record = recorded.run(s_replies())
    review(env, record["id"], "verified")
    [(account_id,)] = env.sql("SELECT id FROM accounts")
    before, files = snapshot(env), env.files()
    again = recorded.run(bank_replies(moved, sf.s_bad_rows), force=True)
    assert recorded.extraction["publication"]["status"] == "kept_reviewed" and again["id"] == record["id"]
    # What was kept beside what this reading found, so the document page can warn when they differ (user report).
    publication = recorded.extraction["publication"]
    assert publication["kept"] == {"statement_type": "bank", "rows": 5} and publication["reading"]["statement_type"] == "bank"
    assert env.sql("SELECT id,display_name FROM accounts") == [(account_id, "SYNTH BANK Savings 3456")]
    assert env.sql("SELECT count(*) FROM accounts WHERE display_name LIKE '%7890'") == [(0,)]
    c_visible(env, account_id)
    assert snapshot(env) == before and amounts(env, record["id"]) == [36, 2, -38, 150000, -50000]
    assert env.files() == files


def test_a_statement_recorded_after_its_rows_were_imported_joins_that_account(env, local_model):
    # User report: Add missed transactions made a card account under a name the statement doesn't print; recording the statement
    # again must not make a second account whose rows count twice.
    recorded = recorded_s(env, local_model)
    ledger = Ledger(env.store)
    account = ledger.create_account("My savings bank", "savings", "USD", last_four="3456")
    preview = ledger.preview_pdf_import(recorded.doc["id"], recorded.doc["current_hash"], account_id=account["id"])
    ledger.import_pdf_transactions(recorded.doc["id"], recorded.doc["current_hash"], account_id=account["id"], reading_id=preview["reading_id"])
    imported = env.sql("SELECT id FROM transactions ORDER BY id")
    record = recorded.run(s_replies())
    assert env.sql("SELECT id FROM accounts") == [(account["id"],)] and env.sql("SELECT account_id FROM statements") == [(account["id"],)]
    assert env.sql("SELECT id FROM transactions ORDER BY id") == imported  # The statement's rows are the imported ones, once each.
    assert {row[0] for row in env.sql("SELECT statement_id FROM transactions")} == {record["id"]}


def test_a_statement_document_is_named_by_its_institution_and_last_four(env, local_model):
    """User request: the document is "Chase 3456", not the model's description; your own description still follows it."""
    recorded = recorded_s(env, local_model)
    recorded.run(s_replies())
    [(institution, four)] = env.sql("SELECT institution,account_last_four FROM accounts")
    assert env.store.document(recorded.doc["id"])["title"] == f"{institution} {four}"
    env.store.set_description(recorded.doc["id"], "Joint")
    assert env.store.document(recorded.doc["id"])["title"] == f"{institution} {four} - Joint"


def test_reading_a_statement_again_leaves_each_row_one_link_to_it_named_as_the_library_names_the_file(env, local_model):
    """User report: a transaction listed its statement four times, by the name it had in the Inbox."""
    recorded = recorded_s(env, local_model)
    recorded.run(s_replies())
    recorded.run(s_replies(), force=True)
    recorded.run(s_replies(), force=True)
    assert env.sql("SELECT record_type,record_id,count(*) FROM financial_evidence_links WHERE source_key LIKE 'extraction:%' "
                   "GROUP BY record_type,record_id HAVING count(*)>1") == []
    [(transaction_id, blob_hash)] = env.sql("SELECT t.id,e.blob_hash FROM transactions t JOIN financial_evidence_links e ON e.record_type='transaction' "
                                            "AND e.record_id=t.id ORDER BY t.id LIMIT 1")
    env.store.library.organize(recorded.doc["id"], blob_hash, "Bank_Statements", "Supported metadata", merchant="Synth Bank", document_date="2026-08-31")
    [(organized,)] = env.sql("SELECT relative_path FROM managed_files WHERE document_id=? AND blob_hash=?", recorded.doc["id"], blob_hash)
    [(added,)] = env.sql("SELECT relative_path FROM occurrences WHERE id=?", recorded.doc["id"])
    assert organized != added
    assert [item["relative_path"] for item in Ledger(env.store).evidence("transaction", transaction_id)] == [organized]


def test_journey_j1_b_a_second_statement_of_a_confirmed_account_keeps_the_automatic_check(env, local_model):
    first = recorded_s(env, local_model)
    first_id = first.run(s_replies())["id"]
    review(env, first_id, "verified")
    [(account_id,)] = env.sql("SELECT id FROM accounts")
    second = recorded_s(env, local_model, "s-again.pdf", sf.s_pages(above=(*sf.S_ABOVE[:2], "Household copy B", *sf.S_ABOVE[2:])))
    record = second.run(s_replies())
    assert record["account_id"] == account_id and record["issues"] == []
    assert env.sql("SELECT review_status,review_source FROM statements WHERE id=?", record["id"]) == [("verified", "automatic")]
    assert second.extraction["publication"]["review_status"] == "verified"
    assert env.sql("SELECT count(*) FROM accounts") == [(1,)]
    c_visible(env, account_id)


def test_journey_j1_a_correction_does_not_skip_the_wait_but_does_for_a_confirmed_account(env):
    """FR-04: the automatic promotion after a correction stays `proposed` while the account waits, and is `verified` otherwise."""
    account, statement_id, _ = waiting(env, status="needs_review")
    corrected = env.manager.ledger.correct("statement", statement_id, {"closing_balance": "1,000.01"})
    assert corrected["review_status"] == "proposed" and env.sql("SELECT review_source FROM statements WHERE id=?", statement_id) == [(None,)]
    c_hidden(env, account)
    doc = env.add("made-by-hand.pdf", sf.c_pages(), read=False)
    hand = env.manager.ledger.create_account("SYNTH BANK", "checking", "USD", last_four="5678")["id"]
    published = env.manager.ledger.publish_statement(statement("5678"), source_of(doc, "extraction:hand"), "needs_review", origin="record")
    assert published["account_id"] == hand
    assert env.manager.ledger.correct("statement", published["id"], {"closing_balance": "1,000.01"})["review_status"] == "verified"


def test_journey_j1_a_undo_keeps_a_row_you_reviewed_one_by_one(env):
    """P15: Undo of a Confirm returns the rows the Confirm decided, not a row with a decision of its own."""
    rows = (("2026-09-03", "SYNTH COFFEE SHOP", -450), ("2026-09-04", "SYNTH BAKERY", -625), ("2026-09-05", "SYNTH PAYROLL", 200000))
    _, statement_id, _ = waiting(env, rows=rows)
    review(env, statement_id, "verified")
    [first, second, third] = [row[0] for row in env.sql("SELECT id FROM transactions WHERE statement_id=? ORDER BY id", statement_id)]
    env.manager.ledger.review("transaction", second, "rejected")
    review(env, statement_id, "needs_review")
    assert env.sql("SELECT id,review_status,review_source FROM transactions WHERE statement_id=? ORDER BY id", statement_id) == [
        (first, "needs_review", None), (second, "rejected", "user"), (third, "needs_review", None)]


def test_journey_j1_a_a_family_deliverys_statement_is_not_held_and_a_record_one_into_its_account_is(env):
    """FR-04 leaves origin 'family' alone; a Record statement into a family-made account that is confirmed keeps the automatic check."""
    doc = env.add("family.pdf", sf.s_pages(), read=False)
    delivered = env.manager.ledger.publish_statement(statement("3456"), source_of(doc, "family:key"), "verified", origin="family")
    assert (delivered["review_status"], delivered["account_confirmed"]) == ("verified", True)
    other = env.add("record.pdf", sf.c_pages(), read=False)
    second = env.manager.ledger.publish_statement(statement("3456", closing=300000), source_of(other, "extraction:second"), "verified", origin="record")
    assert (second["review_status"], second["account_confirmed"], second["account_id"]) == ("verified", True, delivered["account_id"])


# --- FR-09 – FR-15, FR-28: deleting an account (journey J2, SC-12, SC-22) ----------------------------------------------------------

GENERIC_500 = "The library database could not complete this request. Details are in the Home Manager log."
CHANGED = "This account changed since you opened Delete; check the counts again."
CSV_A = b"Date,Description,Amount\n2026-10-04,SYNTH BAKERY,-6.25\n2026-10-05,SYNTH PAYROLL,2000.00\n2026-10-06,SYNTH PHARMACY,-12.40\n"
CSV_B = b"Date,Description,Amount\n2026-07-10,SYNTH GROCER,-20.00\n2026-07-12,SYNTH CAFE,-4.50\n2026-08-04,SYNTH TRANSFER IN,1200.00\n"
MONTHS = (("2026-08-01", "2026-08-31"), ("2026-09-01", "2026-09-30"), ("2026-10-01", "2026-10-31"))


def dump(env_):
    """{table: {rowid: row}} for every table, for a before/after comparison of the whole library. A WITHOUT ROWID table is keyed by the row itself."""
    found = {}
    with env_.store.connection() as db:
        for (table,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
            try:
                found[table] = {row[0]: tuple(row[1:]) for row in db.execute(f'SELECT rowid,* FROM "{table}"')}
            except sqlite3.OperationalError:
                found[table] = {tuple(row): tuple(row) for row in db.execute(f'SELECT * FROM "{table}"')}
    return found


def touched(before, after):
    """{table: (keys removed, keys changed, keys added)} for the tables that differ."""
    found = {}
    for table, old in before.items():
        new = after[table]
        removed = sorted(set(old) - set(new), key=repr)
        changed, added = sorted((key for key in set(old) & set(new) if old[key] != new[key]), key=repr), sorted(set(new) - set(old), key=repr)
        if removed or changed or added:
            found[table] = (removed, changed, added)
    return found


def recorded_w(env_, model, shift=0):
    """W (shift 0), W′ (1) or W″ (2) captured and read by the real reader, ready for Record."""
    doc = env_.add(f"w{shift}.pdf", sf.w_pages(shift))
    service = ReceiptService(env_.store)
    parse_id = env_.reading(doc)
    return Recorded(env_.store, service, doc, parse_id, sf.reading_lines(read_result(service.get(parse_id)["result"])), model)


def w_replies(shift):
    month = 8 + shift
    return bank_replies(lambda lines: sf.w_summary(lines, month), lambda lines: [], end=f"2026-{month:02d}-{31 if month in (8, 10) else 30}")


def receipt_of(ledger, doc, total=4500):
    """A verified receipt of the day of w1's rent line."""
    half = total // 2
    item = {"product_code": None, "quantity": None, "unit_price_minor": None, "discount_minor": None, "taxed": False, "locator": {}}
    return ledger.publish_receipt({
        "merchant": "SYNTH MARKET", "purchase_date": "2026-08-03", "subtotal_minor": total, "tax_minor": 0, "tip_minor": None, "total_minor": total,
        "currency": "USD", "issues": [], "payment_last_four": None, "locator": {"line_ids": ["line-1"]},
        "items": [{**item, "description": "BANANAS", "line_total_minor": half, "category": "groceries"},
                  {**item, "description": "PAPER TOWELS", "line_total_minor": total - half, "category": "household supplies"}]},
        source_of(doc, "extraction:receipt"), "verified")["id"]


class Fixture:
    """The SC-08 fixture, through public paths: account A (W and W′ recorded and confirmed, a CSV import), a verified receipt matched to w1, a
    transfer link from w1 to a transaction of account B, a recurring payment and bill, a category rule, a linked investment account. B is the control."""

    def __init__(self, env_, model):
        self.env = env_
        self.first = first = recorded_w(env_, model, 0)
        self.w = first.run(w_replies(0))
        self.a = env_.sql("SELECT id FROM accounts")[0][0]
        assert (self.w["review_status"], env_.sql("SELECT origin FROM accounts WHERE id=?", self.a)) == ("proposed", [("record",)])
        review(env_, self.w["id"], "verified")  # Confirm: A is on Accounts from here.
        self.second = recorded_w(env_, model, 1).run(w_replies(1))
        assert self.second["account_id"] == self.a if "account_id" in self.second else True
        for record in (self.w, self.second):
            assert env_.client.post(f"/api/finance/statements/{record['id']}/reconcile").status_code == 200  # Their rows count from here.
        self.csv_doc = env_.add("a.csv", CSV_A, read=False)
        assert env_.run(self.csv_doc, account_id=self.a).json()["inserted"] == 3
        self.b = env_.client.post("/api/finance/accounts", json={"institution": "SYNTH CREDIT UNION", "account_type": "checking", "currency": "USD", "last_four": "9021"}).json()["id"]
        assert env_.run(env_.add("b.csv", CSV_B, read=False), account_id=self.b).json()["inserted"] == 3
        self.w1 = env_.sql("SELECT id FROM transactions WHERE statement_id=? ORDER BY id", self.w["id"])[0][0]
        self.b_in = env_.sql("SELECT id FROM transactions WHERE account_id=? AND amount_minor=120000", self.b)[0][0]
        self.receipt = receipt_of(env_.manager.ledger, env_.add("receipt.png", b"synthetic receipt of w1", read=False))
        with env_.store.connection() as db:
            db.execute("INSERT INTO transaction_receipt_links(transaction_id,receipt_id,match_score,match_method,review_status,created_at,updated_at) "
                       "VALUES(?,?,0,'test','verified','t','t')", (self.w1, self.receipt))
            # The import into B already paired w1 with B's deposit as a transfer (the reconcile after an import); make it the user's.
            assert db.execute("UPDATE transaction_links SET review_status='verified' WHERE link_type='transfer' AND from_transaction_id=? AND to_transaction_id=?",
                              (self.w1, self.b_in)).rowcount == 1
            for name, kind in (("SYNTH GYM", "subscription"), ("SYNTH LANDLORD", "bill")):
                db.execute("INSERT INTO merchants(canonical_name,normalized_name,created_at,updated_at) VALUES(?,?,'t','t')", (name, name.lower()))
                db.execute("INSERT INTO recurring_obligations(merchant_id,account_id,obligation_type,expected_amount_minor,currency,frequency,status,confidence_source,kind,"
                           "created_at,updated_at) VALUES((SELECT id FROM merchants WHERE normalized_name=?),?,'subscription',1000,'USD','monthly','verified','user',?,'t','t')",
                           (name.lower(), self.a, kind))
        env_.manager.ledger.add_rule("SYNTH BAKERY", "dining", self.a)
        self.investment = Investments(env_.store).add(AccountInput(name="Linked", kind="hysa", currency="USD", value="1", as_of="2026-06-30", ledger_account_id=self.a))["id"]

    def ids(self):
        statements = [row[0] for row in self.env.sql("SELECT id FROM statements WHERE account_id=?", self.a)]
        transactions = [row[0] for row in self.env.sql("SELECT id FROM transactions WHERE account_id=?", self.a)]
        return statements, transactions

    def b_rows(self):
        return self.env.sql("SELECT * FROM transactions WHERE account_id=? ORDER BY id", self.b)

    def preview(self, account=None):
        response = self.env.client.get(f"/api/finance/accounts/{account or self.a}/delete-preview")
        assert response.status_code == 200, response.text
        return response.json()

    def delete(self, token, account=None):
        return self.env.client.post(f"/api/finance/accounts/{account or self.a}/delete", json={"token": token})


def money_by_month(env_, account=None):
    """Spending (net of refunds) and money in for each month in USD, for the household or one account."""
    tools, found = FinanceTools(env_.store), {}
    for start, end in MONTHS:
        period = PeriodInput(start=start, end=end, account_id=account)
        spending = [row["net_spending"]["minor"] for row in tools.get_spending(period)["by_currency"] if row["currency"] == "USD"]
        inflow = [row["inflow"]["minor"] for row in tools.calculate_cashflow(period)["by_currency"] if row["currency"] == "USD"]
        found[start[:7]] = (sum(spending), sum(inflow))
    return found


def test_journey_j2_deleting_an_account_with_everything_in_it(env, local_model):
    fixture = Fixture(env, local_model)
    a, b = fixture.a, fixture.b
    files = env.files()
    [investment_before] = env.sql("SELECT * FROM investment_accounts WHERE id=?", fixture.investment)
    # 1 (SC-08, FR-09, FR-10): the preview counts what the database holds for A; opening it and cancelling change nothing.
    before = dump(env)
    opened = fixture.preview()
    assert opened["counts"] == {"statements": 2, "transactions": 9, "imports": 1, "receipts": 1, "pay_stubs": 0, "transfer_links": 1, "refund_links": 0,
                                "recurring_payments": 1, "recurring_bills": 1, "category_rules": 1}
    assert (opened["account"]["id"], opened["account"]["display_name"]) == (a, env.sql("SELECT display_name FROM accounts WHERE id=?", a)[0][0])
    assert opened["family"] == {"rows": 0, "copy": None} and len(opened["token"]) == 64
    assert fixture.preview()["token"] == opened["token"]  # The same account gives the same token.
    assert dump(env) == before and env.files() == files  # Cancel: C-unchanged and C-docs.
    spending_before, a_counted = money_by_month(env), money_by_month(env, a)
    assert a_counted["2026-08"][0] != 0 and a_counted["2026-09"][0] != 0, a_counted  # The rows count: that is what the delete takes away.
    # 2 (SC-10, FR-14): another statement lands in A after the dialog opened; Delete with the old token is refused and changes nothing.
    third = recorded_w(env, local_model, 2).run(w_replies(2))
    assert env.sql("SELECT account_id FROM statements WHERE id=?", third["id"]) == [(a,)]
    after_recording, files = dump(env), env.files()  # C-docs from here: the recording added its own document
    refused = fixture.delete(opened["token"])
    assert refused.status_code == 409 and refused.json() == {"detail": CHANGED}, refused.text
    assert dump(env) == after_recording
    fresh = fixture.preview()
    assert fresh["token"] != opened["token"] and (fresh["counts"]["statements"], fresh["counts"]["transactions"]) == (3, 12)
    # 3 (SC-11, FR-15): a fault on the last step (the account row) rolls back every earlier step; no traceback reaches the client.
    with env.store.connection() as db:
        db.execute("CREATE TRIGGER fault BEFORE DELETE ON accounts BEGIN SELECT RAISE(ABORT,'injected fault'); END")
    failed = fixture.delete(fresh["token"])
    assert failed.status_code == 500 and failed.json() == {"detail": GENERIC_500}, failed.text
    assert "Traceback" not in failed.text and "injected" not in failed.text
    assert touched(after_recording, dump(env)) == {} and env.files() == files
    # 4 (FR-11): with the fault removed, the same delete (counts current) succeeds, and only A's rows go.
    with env.store.connection() as db:
        db.execute("DROP TRIGGER fault")
    statements, transactions = fixture.ids()
    b_before, b_account = fixture.b_rows(), env.sql("SELECT * FROM accounts WHERE id=?", b)
    before = dump(env)
    done = fixture.delete(fresh["token"])
    assert done.status_code == 200, done.text
    assert done.json()["deleted"] == a and done.json()["counts"] == fresh["counts"]
    after = dump(env)
    with env.store.connection() as db:
        assert sf.orphans(db, a, statements, transactions) == []  # C-orphans
        assert db.execute("SELECT count(*) FROM accounts WHERE id=?", (a,)).fetchone()[0] == 0
    assert fixture.b_rows() == b_before and env.sql("SELECT * FROM accounts WHERE id=?", b) == b_account  # The control account's rows are exactly as they were.
    assert env.sql("SELECT account_id,kind FROM recurring_obligations ORDER BY kind") == [(None, "bill"), (None, "subscription")]  # OD-4
    [investment_after] = env.sql("SELECT * FROM investment_accounts WHERE id=?", fixture.investment)
    columns = [row[1] for row in env.sql("PRAGMA table_info(investment_accounts)")]
    assert {name: value for name, value in zip(columns, investment_after) if name != "ledger_account_id"} == {
        name: value for name, value in zip(columns, investment_before) if name != "ledger_account_id"}
    assert investment_after[columns.index("ledger_account_id")] is None
    # The exact tables and rows a delete touches: A's rows go (evidence: 3 statements and 12 transactions), the rows that only named A are
    # let go of, and the reconcile after the commit writes its run. Nothing else in the library differs.
    changes = touched(before, after)
    assert {table: (len(gone), len(changed), len(added)) for table, (gone, changed, added) in changes.items()} == {
        "accounts": (1, 0, 0), "statements": (3, 0, 0), "transactions": (12, 0, 0), "transaction_imports": (1, 0, 0), "financial_evidence_links": (15, 0, 0),
        "review_events": (1, 0, 0), "category_rules": (1, 0, 0), "transaction_receipt_links": (1, 0, 0), "transaction_links": (1, 0, 0),
        "recurring_obligations": (0, 2, 0), "investment_accounts": (0, 1, 0), "reconciliation_runs": (0, 0, 1)}, changes
    assert set(changes["transactions"][0]) == {key for key, row in before["transactions"].items() if row[1] == a}  # row = (id, account_id, …)
    assert set(changes["statements"][0]) == {key for key, row in before["statements"].items() if row[1] == a}
    assert set(changes["accounts"][0]) == {a}
    # 5 (SC-09, FR-12): the receipt counts alone; each month is what it was less A's counted amounts plus the receipt.
    spending_after = money_by_month(env)
    for month in spending_before:
        expected_spending = spending_before[month][0] - a_counted[month][0] + (4500 if month == "2026-08" else 0)
        expected_inflow = spending_before[month][1] - a_counted[month][1]
        assert spending_after[month] == (expected_spending, expected_inflow), (month, spending_after[month], expected_spending, expected_inflow)
    assert env.sql("SELECT count(*) FROM transaction_receipt_links") == [(0,)]
    assert env.sql("SELECT review_status FROM receipts WHERE id=?", fixture.receipt) == [("verified",)]  # The receipt itself stays.
    # 6 (FR-13): documents are untouched; W's document offers Record, the CSV offers Import, and recording again makes a new waiting account.
    assert env.files() == files
    run = env.sql("SELECT id FROM extraction_runs WHERE document_id=? ORDER BY created_at DESC LIMIT 1", fixture.first.doc["id"])[0][0]
    assert env.manager.extractions.get(run)["publication"]["removed"] is True
    ledger_status = {doc["id"]: doc["ledger_status"] for doc in env.store.documents(limit=100_000)["items"]}
    assert ledger_status[fixture.first.doc["id"]] is None and ledger_status[fixture.csv_doc["id"]] is None
    fixture.first.run(w_replies(0), force=True)
    [(new_account, origin)] = env.sql("SELECT id,origin FROM accounts WHERE id NOT IN (?)", b)
    assert origin == "record" and new_account != a
    with env.store.connection() as db:
        assert sf.orphans(db, a) == []  # The new statement and rows may reuse the old ids; nothing names the old account.


def family_key(kind, record):
    return hashlib.md5(f"{kind}-{record}".encode()).hexdigest()


def test_journey_j2_every_table_that_names_the_accounts_records_is_cleared_and_the_others_keep_theirs(env):
    """FR-11 table by table, for the rows J2's fixture has none of: splits, tags, payment rejections, income links, corrections, family and
    donation rows, an open question naming a deleted transaction, and a transaction of another account that one of these replaced."""
    ledger = env.manager.ledger
    c = ledger.create_account("SYNTH BANK", "checking", "USD", last_four="1111")["id"]
    d = ledger.create_account("SYNTH OTHER", "checking", "USD", last_four="2222")["id"]
    docs = [env.add(name, pages, read=False) for name, pages in (("c.pdf", sf.c_pages()), ("w.pdf", sf.w_pages()), ("s2.pdf", sf.s2_pages()))]  # Distinct blobs.
    mine = ledger.publish_statement(statement("1111", rows=(("2026-09-03", "SYNTH ONE", -450), ("2026-09-04", "SYNTH TWO", -625))), source_of(docs[0], "extraction:c"), "verified")
    other = ledger.publish_statement({**statement("2222", rows=(("2026-09-05", "SYNTH THREE", -700), ("2026-09-06", "SYNTH FOUR", -800))), "institution": "SYNTH OTHER"},
                                     source_of(docs[1], "extraction:d"), "verified")
    assert (mine["account_id"], other["account_id"]) == (c, d)
    [c1, c2] = [row[0] for row in env.sql("SELECT id FROM transactions WHERE account_id=? ORDER BY id", c)]
    [d1, d2] = [row[0] for row in env.sql("SELECT id FROM transactions WHERE account_id=? ORDER BY id", d)]
    statements, transactions = [mine["id"]], [c1, c2]
    receipt = receipt_of(ledger, env.add("r.png", b"synthetic receipt", read=False))
    with env.store.connection() as db:
        db.execute("INSERT INTO income_records(document_id,blob_hash,currency,review_status,created_at,updated_at) VALUES(?,?,'USD','verified','t','t')",
                   (docs[2]["id"], docs[2]["current_hash"]))
        stub = db.execute("SELECT max(id) FROM income_records").fetchone()[0]
        db.execute("INSERT INTO investment_accounts(name,kind,currency,source,created_at,updated_at) VALUES('SYNTH INV','hysa','USD','manual','t','t')")
        investment = db.execute("SELECT max(id) FROM investment_accounts").fetchone()[0]
        db.execute("INSERT INTO investment_events(account_id,event_date,event_type,amount_minor,review_status,created_at,transaction_id,transaction_link) "
                   "VALUES(?,'2026-09-03','contribution',450,'verified','t',?,'user')", (investment, c1))
        event = db.execute("SELECT max(id) FROM investment_events").fetchone()[0]
        for transaction in (c1, d1):
            db.execute("INSERT INTO transaction_receipt_links(transaction_id,receipt_id,match_score,match_method,review_status,created_at,updated_at) VALUES(?,?,0,'t','proposed','t','t')",
                       (transaction, receipt))
            db.execute("INSERT INTO transaction_income_links(transaction_id,income_record_id,match_score,match_method,review_status,created_at,updated_at) VALUES(?,?,0,'t','proposed','t','t')",
                       (transaction, stub))
            db.execute("INSERT INTO category_splits(receipt_id,transaction_id,category,amount_minor) VALUES(?,?,'groceries',100)", (receipt, transaction))
            db.execute("INSERT INTO tax_tags(transaction_id,kind,line,amount_minor,currency,tax_date,source,review_status,created_at,updated_at) "
                       "VALUES(?,'itemized','x',100,'USD','2026-09-03','user','verified','t','t')", (transaction,))
        db.execute("INSERT INTO investment_payment_rejections(event_id,transaction_id,created_at) VALUES(?,?,'t')", (event, c1))
        db.execute("INSERT INTO transaction_links(link_type,from_transaction_id,to_transaction_id,match_score,match_method,review_status,created_at,updated_at) "
                   "VALUES('transfer',?,?,0,'t','verified','t','t'),('refund',?,?,0,'t','proposed','t','t')", (c1, d1, d2, c2))
        db.execute("UPDATE transactions SET replaced_by=? WHERE id=?", (c1, d2))
        for kind, record in (("transaction", c1), ("statement", mine["id"]), ("transaction", d1), ("statement", other["id"])):
            db.execute("INSERT INTO record_corrections(record_type,record_id,field,created_at) VALUES(?,?,'x','t')", (kind, record))
            db.execute("INSERT INTO review_events(record_type,record_id,previous_status,new_status,created_at) VALUES(?,?,'a','b','t')", (kind, record))
            db.execute("INSERT INTO family_corrections(key,direction,member_id,record_type,record_id,field,status,created_at,updated_at) VALUES(?,'sent','m',?,?,'x','pending','t','t')",
                       (family_key(kind, record), kind, record))
            db.execute("INSERT INTO reconciliation_issues(issue_type,record_type,record_id,detail_json,status,created_at,updated_at) VALUES('x',?,?,'{}','open','t','t')", (kind, record))
        for record in (mine["id"], other["id"]):
            db.execute("INSERT INTO family_assignments(record_type,record_id,family_record_key,status,updated_at) VALUES('statement',?,?,'unassigned','t')", (record, f"key-{record}"))
            db.execute("INSERT INTO donation_checks(document_id,blob_hash,record_type,record_id,document_type,extraction_run_id,extraction_version,proposal_json,answers_json,"
                       "source_kind,status,created_at,updated_at) VALUES(?,?,'statement',?,'bank_statement','r','v','{}','{}','native_pdf','draft','t','t')", (docs[0]["id"], docs[0]["current_hash"], record))
        # Open questions about a match: one naming a transaction of C (it goes), one naming only D's (it stays), and one that is not JSON-shaped.
        for offset, detail in enumerate(({"candidate_transaction_ids": [c2, d1]}, {"candidate_transaction_ids": [d1, d2]}, {"other": 1})):
            db.execute("INSERT INTO reconciliation_issues(issue_type,record_type,record_id,detail_json,status,created_at,updated_at) VALUES('ambiguous_receipt_match','receipt',?,?,'open','t','t')",
                       (receipt + offset, json.dumps(detail)))
        db.execute("INSERT INTO tax_rules(pattern,account_id,kind,line,created_at,updated_at) VALUES('SYNTH',?,'tax_payment','x','t','t'),('SYNTH2',?,'tax_payment','x','t','t')", (c, d))
        db.execute("INSERT INTO category_rules(pattern,category,account_id,created_at,updated_at) VALUES('A','dining',?,'t','t'),('B','dining',?,'t','t')", (c, d))
    other_before = {"transactions": env.sql("SELECT * FROM transactions WHERE account_id=?", d), "statements": env.sql("SELECT * FROM statements WHERE account_id=?", d)}
    preview = env.client.get(f"/api/finance/accounts/{c}/delete-preview").json()
    assert preview["counts"]["receipts"] == 1 and preview["counts"]["pay_stubs"] == 1 and preview["counts"]["transfer_links"] == 1 and preview["counts"]["refund_links"] == 1
    assert env.client.post(f"/api/finance/accounts/{c}/delete", json={"token": preview["token"]}).status_code == 200
    with env.store.connection() as db:
        assert sf.orphans(db, c, statements, transactions) == []
        assert db.execute("SELECT count(*) FROM transactions WHERE replaced_by IN (?,?)", (c1, c2)).fetchone()[0] == 0
    # Another account's rows are as they were, except what pointed into C.
    assert env.sql("SELECT * FROM transactions WHERE account_id=? AND id<>?", d, d2) == [row for row in other_before["transactions"] if row[0] != d2]
    assert env.sql("SELECT replaced_by FROM transactions WHERE id=?", d2) == [(None,)] and env.sql("SELECT * FROM statements WHERE account_id=?", d) == other_before["statements"]
    assert env.sql("SELECT record_type,record_id FROM record_corrections ORDER BY id") == [("transaction", d1), ("statement", other["id"])]
    assert env.sql("SELECT record_type,record_id FROM family_assignments") == [("statement", other["id"])]
    assert env.sql("SELECT record_type,record_id FROM donation_checks") == [("statement", other["id"])]
    assert env.sql("SELECT key FROM family_corrections ORDER BY key") == sorted([(family_key("statement", other["id"]),), (family_key("transaction", d1),)])
    assert env.sql("SELECT count(*) FROM tax_tags") == [(1,)] and env.sql("SELECT transaction_id FROM tax_tags") == [(d1,)]
    assert env.sql("SELECT DISTINCT transaction_id FROM category_splits WHERE transaction_id IS NOT NULL") == [(d1,)] and env.sql("SELECT transaction_id FROM transaction_receipt_links") == [(d1,)]
    assert env.sql("SELECT transaction_id FROM transaction_income_links") == [(d1,)] and env.sql("SELECT count(*) FROM transaction_links") == [(0,)]
    assert env.sql("SELECT count(*) FROM investment_payment_rejections") == [(0,)]
    assert env.sql("SELECT transaction_id,transaction_link FROM investment_events") == [(None, None)] and env.sql("SELECT count(*) FROM investment_accounts") == [(1,)]
    assert [json.loads(row[0]) for row in env.sql("SELECT detail_json FROM reconciliation_issues WHERE issue_type='ambiguous_receipt_match' ORDER BY id")] == [
        {"candidate_transaction_ids": [d1, d2]}, {"other": 1}]
    assert env.sql("SELECT pattern FROM tax_rules") == [("SYNTH2",)] and env.sql("SELECT pattern FROM category_rules") == [("B",)]
    assert env.sql("SELECT count(*) FROM receipts") == [(1,)] and env.sql("SELECT count(*) FROM income_records") == [(1,)]  # Their other side stays.


def test_journey_j2_a_missing_account_is_404_the_body_is_strict_and_a_fault_in_any_step_leaves_everything(env):
    assert env.client.get("/api/finance/accounts/999/delete-preview").status_code == 404
    assert env.client.post("/api/finance/accounts/999/delete", json={"token": "x"}).status_code == 404
    account, _, _ = waiting(env)
    before = dump(env)
    for body in ({}, {"token": ""}, {"token": 5}, {"token": "x", "extra": 1}):
        assert env.client.post(f"/api/finance/accounts/{account}/delete", json=body).status_code == 422
    assert env.client.post(f"/api/finance/accounts/{account}/delete", json={"token": "0" * 64}).json() == {"detail": CHANGED}
    # A fault at the first step, not only the last: the trigger fires on the first table the delete writes.
    token = env.client.get(f"/api/finance/accounts/{account}/delete-preview").json()["token"]
    with env.store.connection() as db:
        db.execute("CREATE TRIGGER fault BEFORE DELETE ON transactions BEGIN SELECT RAISE(ABORT,'injected fault'); END")
    assert env.client.post(f"/api/finance/accounts/{account}/delete", json={"token": token}).status_code == 500
    assert touched(before, dump(env)) == {}
    with env.store.connection() as db:
        db.execute("DROP TRIGGER fault")
    assert env.client.post(f"/api/finance/accounts/{account}/delete", json={"token": token}).status_code == 200  # The retry with the same token.


def test_sc12_an_unconfirmed_account_is_deleted_with_its_statement_and_rows(env, local_model):
    recorded = recorded_s(env, local_model)
    record = recorded.run(s_replies())
    [(account, origin)] = env.sql("SELECT id,origin FROM accounts")
    assert origin == "record" and [row["id"] for row in env.client.get("/api/finance/accounts/waiting").json()] == [account]
    files = env.files()
    transactions = [row[0] for row in env.sql("SELECT id FROM transactions")]
    assert len(transactions) == 5
    preview = env.client.get(f"/api/finance/accounts/{account}/delete-preview").json()  # From the document page or the Waiting for confirm group.
    assert (preview["counts"]["statements"], preview["counts"]["transactions"]) == (1, 5)
    assert env.client.post(f"/api/finance/accounts/{account}/delete", json={"token": preview["token"]}).status_code == 200
    with env.store.connection() as db:
        assert sf.orphans(db, account, [record["id"]], transactions) == []
    assert env.sql("SELECT count(*) FROM accounts") == [(0,)] and env.sql("SELECT count(*) FROM statements") == [(0,)] and env.sql("SELECT count(*) FROM transactions") == [(0,)]
    assert env.client.get("/api/finance/accounts/waiting").json() == [] and env.files() == files
    assert recorded.extraction["id"] and env.manager.extractions.get(recorded.extraction["id"])["publication"]["removed"] is True
    again = recorded.run(s_replies(), force=True)  # The document offers Record again, and it makes a new account that waits.
    assert again["review_status"] == "proposed" and len(env.client.get("/api/finance/accounts/waiting").json()) == 1


def test_sc22_a_delete_reaches_the_family_rows_in_this_library_and_the_dialog_counts_them(env, monkeypatch):
    """P9: the family rows this library holds are deleted with the records; the family's copy of the library drops them at the next share."""
    from home_manager.finance.family_routing import FamilyRouting
    account, statement_id, doc = waiting(env)
    review(env, statement_id, "verified")
    [transaction] = [row[0] for row in env.sql("SELECT id FROM transactions")]
    routing = FamilyRouting(env.store)
    routing.refresh({}, [])
    assert routing.get("statement", statement_id)["status"] == "unassigned"  # P-check: the statement is routed
    with env.store.connection() as db:
        db.execute("INSERT INTO family_corrections(key,direction,member_id,record_type,record_id,field,status,created_at,updated_at) VALUES('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','sent','m','transaction',?,'category','pending','t','t')", (transaction,))
        env.manager.ledger.add_evidence(db, "transaction", transaction, source_of(doc, "family:key-1"), {"line_ids": ["page-1-line-1"]})
    preview = env.client.get(f"/api/finance/accounts/{account}/delete-preview").json()
    assert preview["family"] == {"rows": 3, "copy": None}  # One assignment, one correction, one family delivery's evidence.
    # The family's copy: a member who publishes to a family has the rows made by the last publish in it, and a member on the family's own computer all of them.
    row = env.sql("SELECT max(created_at) FROM transactions")[0][0]
    link = {"family_id": "f", "publishing": True, "published_at": row}
    with env.store.connection() as db:
        db.execute("UPDATE statements SET created_at='9999-01-01T00:00:00+00:00' WHERE id=?", (statement_id,))
    for profile, expected in (({"family": {**link}}, {"statements": 0, "transactions": 1}), ({"family": {**link, "published_at": "0000"}}, {"statements": 0, "transactions": 0}),
                              ({"family": {**link, "published_at": None, "local": True}}, {"statements": 1, "transactions": 1}), ({"family": {**link, "publishing": False}}, None),
                              ({"family": {**link, "published_at": None}}, None), ({}, None)):
        monkeypatch.setattr(env.manager, "profile", profile)
        assert env.manager.delete_preview(account)["family"] == {"rows": 3, "copy": expected}, profile
    monkeypatch.setattr(env.manager, "profile", None)
    assert env.client.post(f"/api/finance/accounts/{account}/delete", json={"token": preview["token"]}).status_code == 200
    with env.store.connection() as db:
        assert sf.orphans(db, account, [statement_id], [transaction]) == []
        assert db.execute("SELECT count(*) FROM family_assignments").fetchone()[0] == 0 and db.execute("SELECT count(*) FROM family_corrections").fetchone()[0] == 0
    with pytest.raises(ValueError, match="no family assignment"):
        routing.get("statement", statement_id)
    assert not [item for item in routing.list() if item["record_type"] == "statement"] and routing.pending() == []
