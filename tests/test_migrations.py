"""A failed schema upgrade keeps earlier steps and the pre-upgrade copy, and the app still starts and says what happened."""

import re
import sqlite3

import pytest

from home_manager.app.manager import Manager
from home_manager.library import storage
from home_manager.library.scanner import ScanLimits
from home_manager.library.storage import MIGRATIONS, MigrationError, Store, readable_database

LATEST = MIGRATIONS[-1][0]
NEXT = LATEST + 1


def version_of(root):
    db = sqlite3.connect(root / "inventory.sqlite3")
    try:
        return db.execute("PRAGMA user_version").fetchone()[0]
    finally:
        db.close()


def tables(root):
    db = sqlite3.connect(root / "inventory.sqlite3")
    try:
        return {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    finally:
        db.close()


@pytest.fixture
def next_step(tmp_path, monkeypatch):
    """next_step(text) adds one more schema script after the real ones (or rewrites it) and returns its path."""
    script = tmp_path / f"{NEXT:03d}_test_step.sql"

    def add(text):
        script.write_text(text)
        monkeypatch.setattr(storage, "MIGRATIONS", [*MIGRATIONS, (NEXT, script)])
        return script
    return add


def test_a_failing_step_keeps_earlier_steps_and_the_pre_upgrade_copy(tmp_path, next_step):
    root = tmp_path / "managed"
    Store(root).close()
    next_step(f"CREATE TABLE half_done(x);\nTHIS IS NOT SQL;\nPRAGMA user_version={NEXT};")
    with pytest.raises(MigrationError) as failure:
        Store(root)
    error = failure.value
    assert (error.number, error.version) == (NEXT, LATEST)
    assert f"step {NEXT:03d}" in str(error) and error.snapshot.name in str(error)
    assert error.snapshot == root / f"inventory.before-v{NEXT}.sqlite3" and readable_database(error.snapshot)
    assert version_of(root) == LATEST
    assert "half_done" not in tables(root)  # The failed step left nothing behind.
    # Fixed script: the next start resumes and keeps the copy it already had.
    next_step(f"CREATE TABLE half_done(x);\nPRAGMA user_version={NEXT};")
    Store(root).close()
    assert version_of(root) == NEXT and "half_done" in tables(root)
    assert error.snapshot.exists()


def receipt_with_lines(store):
    """One receipt with an item and a reward: rows that cascade from receipts."""
    stamp, digest = "2026-09-30T00:00:00+00:00", "a" * 64
    with store.connection() as db:
        db.execute("INSERT INTO blobs VALUES(?,1,?)", (digest, stamp))
        db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at) VALUES('job','root','completed',?,?)", (stamp, stamp))
        db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,current_hash,first_seen,last_seen,last_job) "
                   "VALUES('root','r.png','r.png',?,?,?,'job')", (digest, stamp, stamp))
        db.execute("INSERT INTO receipts(document_id,blob_hash,currency,review_status,created_at,updated_at) VALUES(1,?,'USD','verified',?,?)", (digest, stamp, stamp))
        db.execute("INSERT INTO receipt_items(receipt_id,position,description,review_status) VALUES(1,1,'MILK','verified')")
        db.execute("INSERT INTO receipt_rewards(receipt_id,position,kind,description,locator_json) VALUES(1,1,'earned','points','{}')")


def counts(root, *names):
    db = sqlite3.connect(root / "inventory.sqlite3")
    try:
        return [db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in names]
    finally:
        db.close()


def test_a_table_rebuild_keeps_the_rows_that_cascade_from_it(tmp_path, next_step):
    # SQLite's rebuild procedure (new table, copy, drop, rename): with foreign keys on, the DROP would delete the receipt's lines.
    root = tmp_path / "managed"
    store = Store(root)
    receipt_with_lines(store)
    with store.connection() as db:
        create = re.sub(r'^CREATE TABLE\s+"?receipts"?', "CREATE TABLE receipts_new", db.execute("SELECT sql FROM sqlite_schema WHERE name='receipts'").fetchone()[0])
        # Child-table triggers referencing receipts must be recreated around the rename.
        triggers = db.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND name GLOB 'receipt_*_review_*'").fetchall()
    store.close()
    drop = "".join(f"DROP TRIGGER {name};\n" for name, _ in triggers)
    restore = "".join(f"{sql};\n" for _, sql in triggers)
    next_step(f"{drop}{create};\nINSERT INTO receipts_new SELECT * FROM receipts;\nDROP TABLE receipts;\n"
              f"ALTER TABLE receipts_new RENAME TO receipts;\n{restore}PRAGMA user_version={NEXT};")
    store = Store(root)
    try:
        with store.connection() as db:
            assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1  # Back on for the app.
    finally:
        store.close()
    assert version_of(root) == NEXT
    assert counts(root, "receipts", "receipt_items", "receipt_rewards") == [1, 1, 1]


def test_a_step_that_breaks_references_is_rolled_back(tmp_path, next_step):
    root = tmp_path / "managed"
    store = Store(root)
    receipt_with_lines(store)
    store.close()
    next_step(f"DELETE FROM receipts;\nPRAGMA user_version={NEXT};")  # Would orphan the item and the reward.
    with pytest.raises(MigrationError) as failure:
        Store(root)
    assert failure.value.number == NEXT and "broken references" in str(failure.value.__cause__)
    assert version_of(root) == LATEST
    assert counts(root, "receipts", "receipt_items", "receipt_rewards") == [1, 1, 1]


def test_a_step_that_does_not_record_its_version_is_refused(tmp_path, next_step):
    root = tmp_path / "managed"
    Store(root).close()
    next_step("CREATE TABLE forgot_version(x);")
    with pytest.raises(MigrationError) as failure:
        Store(root)
    assert failure.value.number == NEXT
    assert version_of(root) == LATEST
    assert "forgot_version" not in tables(root)  # Checked before the step commits.


def test_an_unreadable_pre_upgrade_copy_is_replaced(tmp_path, next_step):
    root = tmp_path / "managed"
    Store(root).close()
    copy = root / f"inventory.before-v{NEXT}.sqlite3"
    copy.write_bytes(b"damaged")
    next_step(f"PRAGMA user_version={NEXT};")
    Store(root).close()
    assert readable_database(copy)
    db = sqlite3.connect(copy)
    try:
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
    finally:
        db.close()


def test_a_damaged_database_is_not_upgraded(tmp_path, next_step):
    root = tmp_path / "managed"
    Store(root).close()
    db = sqlite3.connect(root / "inventory.sqlite3")
    try:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("CREATE TABLE filler(id INTEGER PRIMARY KEY, body TEXT)")
        db.execute("CREATE INDEX filler_body ON filler(body)")
        db.executemany("INSERT INTO filler(body) VALUES(?)", [(f"row {i} " * 20,) for i in range(2000)])
        db.commit()
        page = db.execute("PRAGMA page_size").fetchone()[0]
    finally:
        db.close()
    data = bytearray((root / "inventory.sqlite3").read_bytes())
    for start in range(len(data) - 6 * page, len(data), page):  # Scribble over the last pages (filler rows and index).
        data[start + 100:start + page - 100] = b"\xff" * (page - 200)
    (root / "inventory.sqlite3").write_bytes(bytes(data))
    next_step(f"CREATE TABLE never(x);\nPRAGMA user_version={NEXT};")
    with pytest.raises(MigrationError) as failure:
        Store(root)
    assert failure.value.number is None and "integrity check" in str(failure.value)
    assert version_of(root) == LATEST
    assert not (root / f"inventory.before-v{NEXT}.sqlite3").exists()


def test_056_makes_pensions_income_and_keeps_values_and_forms():
    """Investment kinds made specific (docs/planning.md "Kinds made specific"): rebuilt tables keep their rows and take the new values."""
    db = sqlite3.connect(":memory:")
    try:
        for number, script in MIGRATIONS:
            if number < 56:
                db.executescript(script.read_text())
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", ("a" * 64,))
        account = db.execute("INSERT INTO investment_accounts(kind,name,currency,source,created_at,updated_at) VALUES('pension','Pension','USD','manual','t','t')").lastrowid
        db.execute("INSERT INTO investment_valuations(account_id,as_of,value_minor,source,review_status,created_at,updated_at) VALUES(?,'2026-09-01',5,'manual','verified','t','t')",
                   (account,))
        form = db.execute("INSERT INTO tax_forms(institution,tax_year,currency,blob_hash,review_status,created_at,updated_at) VALUES('X',2026,'USD',?,'verified','t','t')",
                          ("a" * 64,)).lastrowid
        db.execute("INSERT INTO tax_form_boxes(form_id,form,box,label,amount_minor) VALUES(?,'1099-INT','1','Interest',100)", (form,))
        db.commit()
        storage.apply_migrations(db, 55)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        assert db.execute("SELECT value_model FROM investment_kinds WHERE key='pension'").fetchone()[0] == "income"
        assert db.execute("SELECT value_minor FROM investment_valuations WHERE account_id=?", (account,)).fetchone()[0] == 5
        assert db.execute("SELECT yield_bp,reinvest,beneficiary FROM investment_accounts WHERE id=?", (account,)).fetchone() == (0, 1, None)
        assert db.execute("SELECT count(*) FROM tax_form_boxes WHERE form_id=?", (form,)).fetchone()[0] == 1
        assert db.execute("SELECT fixed_bp,inflation_semiannual_bp FROM ibond_rates WHERE period_start='2023-11-01'").fetchone() == (130, 197)
        db.execute("INSERT INTO tax_form_boxes(form_id,form,box,label,amount_minor) VALUES(?,'1099-Q','1','Gross distribution',100)", (form,))
        db.execute("INSERT INTO investment_valuations(account_id,as_of,value_minor,source,review_status,created_at,updated_at) VALUES(?,'2026-10-01',5,'quote','verified','t','t')",
                   (account,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO price_quotes(source,symbol,currency,as_of,price,fetched_at) VALUES('elsewhere','BTC','USD','2026-10-01','1','t')")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO ibond_rates(period_start,fixed_bp,inflation_semiannual_bp) VALUES('2026-11-15',0,0)")
    finally:
        db.close()


def test_064_drops_the_dead_columns_and_keeps_the_rows():
    """The 2026-09-30 audit's dead columns (docs/development.md "Database checks") go; the rows and what links to them stay."""
    db = sqlite3.connect(":memory:")
    try:
        for number, script in MIGRATIONS:
            if number < 64:
                db.executescript(script.read_text())
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", ("a" * 64,))
        db.execute("INSERT INTO jobs(id,source_root,year,month,status,created_at,updated_at) VALUES('job','root',2026,9,'completed','t','t')")
        db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,folder_year,folder_month,current_hash,first_seen,last_seen,last_job) "
                   "VALUES('root','r.png','r.png',2026,9,?,'t','t','job')", ("a" * 64,))
        account = db.execute("INSERT INTO investment_accounts(kind,name,currency,source,created_at,updated_at) VALUES('brokerage','B','USD','manual','t','t')").lastrowid
        first = db.execute("INSERT INTO investment_events(account_id,event_date,event_type,amount_minor,document_id,review_status,created_at) "
                           "VALUES(?,'2026-09-01','dividend',500,1,'verified','t')", (account,)).lastrowid
        db.execute("INSERT INTO investment_events(account_id,event_date,event_type,amount_minor,reverses_event_id,review_status,created_at) "
                   "VALUES(?,'2026-09-02','dividend',-500,?,'verified','t')", (account, first))
        db.commit()
        storage.apply_migrations(db, 63)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST

        def columns(table):
            return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        assert not {"year", "month"} & columns("jobs") and not {"folder_year", "folder_month"} & columns("occurrences")
        assert "reverses_event_id" not in columns("investment_events")
        assert db.execute("SELECT count(*) FROM investment_events WHERE account_id=?", (account,)).fetchone()[0] == 2
        assert db.execute("SELECT document_id FROM investment_events WHERE id=?", (first,)).fetchone()[0] == 1
        assert db.execute("SELECT strict FROM pragma_table_list WHERE name='investment_events'").fetchone()[0] == 1
        assert {"investment_events_account", "investment_events_confirmation", "investment_events_source"} <= \
            {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='index' AND tbl_name='investment_events'")}
    finally:
        db.close()


def test_065_drops_the_doubled_type_from_generated_account_names_only():
    """"Household checking checking" becomes "Household checking"; a name the user chose stays as it is."""
    db = sqlite3.connect(":memory:")
    try:
        for number, script in MIGRATIONS:
            if number < 65:
                db.executescript(script.read_text())
        rows = [("Household checking", "checking", "Household checking checking", None),
                ("Family Savings", "savings", "Family Savings savings 1234", "1234"),
                ("Chase", "checking", "Chase checking", None),  # The type isn't in the institution.
                ("Superchecking", "checking", "Superchecking checking", None),  # Not the type as a word.
                ("Household checking", "savings", "Household checking savings", None),
                ("My credit card", "credit_card", "Groceries card", None)]  # Chosen by the user.
        for institution, kind, name, last_four in rows:
            db.execute("INSERT INTO accounts(institution,account_type,display_name,account_last_four,currency,created_at,updated_at) VALUES(?,?,?,?,'USD','t','t')",
                       (institution, kind, name, last_four))
        db.commit()
        storage.apply_migrations(db, 64)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        # 074 then capitalizes the type in the names still in the generated form.
        assert [row[0] for row in db.execute("SELECT display_name FROM accounts ORDER BY id")] == [
            "Household checking", "Family Savings 1234", "Chase Checking", "Superchecking Checking", "Household checking Savings", "Groceries card"]
    finally:
        db.close()


def test_079_keeps_one_link_per_file_reading_and_every_other_kind_of_link():
    """Three readings of file A linked transaction 1 three times: the newest stays. Its link to file B's reading, its import link
    and transaction 2's own reading link stay."""
    db = sqlite3.connect(":memory:")
    try:
        for number, script in MIGRATIONS:
            if number < 79:
                db.executescript(script.read_text())
        links = [(1, "A", "extraction:r1"), (1, "A", "extraction:r2"), (1, "A", "import:i1"), (1, "A", "extraction:r3"), (1, "B", "extraction:r4"),
                 (2, "A", "extraction:r1")]
        for record_id, blob, key in links:
            db.execute("INSERT INTO financial_evidence_links(record_type,record_id,document_id,blob_hash,source_key,locator_json,created_at) "
                       "VALUES('transaction',?,1,?,?,'{}','t')", (record_id, blob, key))
        db.commit()
        storage.apply_migrations(db, 78)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        assert db.execute("SELECT record_id,blob_hash,source_key FROM financial_evidence_links ORDER BY id").fetchall() == [
            (1, "A", "import:i1"), (1, "A", "extraction:r3"), (1, "B", "extraction:r4"), (2, "A", "extraction:r1")]
    finally:
        db.close()


def test_078_capitalizes_every_word_of_the_type_in_generated_account_names_only():
    """"Synth Card Credit card 9999" (074's name) becomes "Synth Card Credit Card 9999"; a chosen name and one that leaves the
    type out stay."""
    db = sqlite3.connect(":memory:")
    try:
        for number, script in MIGRATIONS:
            if number < 78:
                db.executescript(script.read_text())
        for institution, name, last_four in (("Synth Card", "Synth Card Credit card 9999", "9999"), ("Synth Bank", "Synth Bank Credit card", None),
                                             ("Visa credit card", "Visa credit card", None), ("Synth Card", "Travel card", "1111")):
            db.execute("INSERT INTO accounts(institution,account_type,display_name,account_last_four,currency,created_at,updated_at) "
                       "VALUES(?,'credit_card',?,?,'USD','t','t')", (institution, name, last_four))
        db.commit()
        storage.apply_migrations(db, 77)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        assert [row[0] for row in db.execute("SELECT display_name FROM accounts ORDER BY id")] == [
            "Synth Card Credit Card 9999", "Synth Bank Credit Card", "Visa credit card", "Travel card"]
    finally:
        db.close()


def test_074_capitalizes_the_type_in_generated_account_names_only():
    """"Chase savings 1234" becomes "Chase Savings 1234" (docs/money.md "Money pages"); a name the user chose, one that leaves
    the type out, and one already capitalized stay as they are."""
    db = sqlite3.connect(":memory:")
    try:
        for number, script in MIGRATIONS:
            if number < 74:
                db.executescript(script.read_text())
        rows = [("JPMorgan Chase Bank, N.A.", "savings", "JPMorgan Chase Bank, N.A. savings 1234", "1234"),
                ("First Local Bank", "checking", "First Local Bank checking", None),
                ("Synth Card", "credit_card", "Synth Card credit card 9999", "9999"),
                ("Household checking", "checking", "Household checking", None),  # The type is left out (065).
                ("Chase", "savings", "Rainy day fund", None),  # Chosen by the user.
                ("Chase", "checking", "Chase Checking", None)]  # Already capitalized.
        for institution, kind, name, last_four in rows:
            db.execute("INSERT INTO accounts(institution,account_type,display_name,account_last_four,currency,created_at,updated_at) VALUES(?,?,?,?,'USD','t','t')",
                       (institution, kind, name, last_four))
        db.commit()
        storage.apply_migrations(db, 73)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        assert [row[0] for row in db.execute("SELECT display_name FROM accounts ORDER BY id")] == [
            "JPMorgan Chase Bank, N.A. Savings 1234", "First Local Bank Checking", "Synth Card Credit Card 9999", "Household checking",
            "Rainy day fund", "Chase Checking"]
    finally:
        db.close()


def test_067_makes_bills_receipts_and_keeps_what_named_them():
    """A bill becomes a receipt with document_kind 'bill' (docs/money.md "Bills and their lines"): its correction, review,
    evidence and family assignment follow it, the payment a person named becomes its verified match, and model-assigned
    housing items wait to be re-sorted."""
    db = sqlite3.connect(":memory:")
    try:
        for number, script in MIGRATIONS:
            if number < 67:
                db.executescript(script.read_text())
        for digest in ("a" * 64, "b" * 64):
            db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", (digest,))
        db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at) VALUES('job','root','completed','t','t')")
        bill_doc, receipt_doc = (db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,current_hash,first_seen,last_seen,last_job) "
                                            "VALUES('root',?,?,?,'t','t','job')", (name, name, digest)).lastrowid
                                 for name, digest in (("bill.png", "a" * 64), ("receipt.png", "b" * 64)))
        provider = db.execute("INSERT INTO merchants(canonical_name,normalized_name,created_at,updated_at) VALUES('City Power','CITY POWER','t','t')").lastrowid
        account = db.execute("INSERT INTO accounts(institution,account_type,display_name,currency,created_at,updated_at) "
                             "VALUES('Bank','checking','Bank','USD','t','t')").lastrowid
        payment = db.execute("INSERT INTO transactions(account_id,posted_date,description_raw,amount_minor,currency,transaction_type,origin,review_status,"
                             "source_fingerprint,created_at,updated_at) VALUES(?,'2026-09-22','CITY POWER',-4500,'USD','purchase','import','verified','f','t','t')",
                             (account,)).lastrowid
        bill = db.execute("INSERT INTO bills(document_id,blob_hash,provider_merchant_id,issue_date,due_date,amount_due_minor,currency,payment_status,"
                          "review_status,created_at,updated_at,payment_transaction_id) VALUES(?,?,?,'2026-09-01','2026-09-20',4500,'USD','paid','verified','t','t',?)",
                          (bill_doc, "a" * 64, provider, payment)).lastrowid
        db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,created_at) VALUES('bill',?,'provider','City Power','CITY PWR','t')", (bill,))
        db.execute("INSERT INTO review_events(record_type,record_id,previous_status,new_status,created_at) VALUES('bill',?,'proposed','verified','t')", (bill,))
        db.execute("INSERT INTO financial_evidence_links(record_type,record_id,document_id,blob_hash,source_key,locator_json,created_at) "
                   "VALUES('bill',?,?,?,'extraction:x','{}','t')", (bill, bill_doc, "a" * 64))
        db.execute("INSERT INTO family_assignments(record_type,record_id,family_record_key,status,updated_at) VALUES('bill',?,'key','unassigned','t')", (bill,))
        receipt = db.execute("INSERT INTO receipts(document_id,blob_hash,currency,review_status,created_at,updated_at) VALUES(?,?,'USD','verified','t','t')",
                             (receipt_doc, "b" * 64)).lastrowid
        for position, (category, source) in enumerate((("housing", "model"), ("housing", "user"), ("groceries", "model")), 1):
            db.execute("INSERT INTO receipt_items(receipt_id,position,description,category,category_source,review_status) VALUES(?,?,'x',?,?,'verified')",
                       (receipt, position, category, source))
        db.commit()
        storage.apply_migrations(db, 66)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        assert db.execute("SELECT count(*) FROM sqlite_schema WHERE name='bills'").fetchone()[0] == 0
        moved = db.execute("SELECT id,document_kind,merchant_id,purchase_date,total_minor,amount_due_minor,due_date FROM receipts WHERE blob_hash=?",
                           ("a" * 64,)).fetchone()
        assert moved[1:] == ("bill", provider, "2026-09-20", 4500, 4500, "2026-09-20")
        assert db.execute("SELECT record_type,record_id,field FROM record_corrections").fetchone() == ("receipt", moved[0], "merchant")
        for table in ("review_events", "financial_evidence_links", "family_assignments"):
            assert db.execute(f"SELECT record_type,record_id FROM {table}").fetchone() == ("receipt", moved[0]), table
        assert db.execute("SELECT transaction_id,review_status FROM transaction_receipt_links WHERE receipt_id=?", (moved[0],)).fetchone() == (payment, "verified")
        assert [row[0] for row in db.execute("SELECT category_source FROM receipt_items WHERE receipt_id=? ORDER BY position", (receipt,))] == [
            "legacy", "user", "model"]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        db.close()


DOCUMENT_FORM_COLUMNS = {"receipts": ("receipt_kind", "details_json", "pending_details_json", "printed_total_minor"),
                         "receipt_items": ("details_json",), "income_records": ("details_json",), "income_lines": ("details_json",),
                         "statements": ("details_json",)}


def pre_document_forms(db):
    """A library at the last version before document forms (069): a fuel-like receipt with a PUMP 17 item, a dining
    receipt, a pay stub with a line and a bank statement with transactions. Returns their ids."""
    for digest in ("a" * 64, "b" * 64, "c" * 64, "d" * 64):
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", (digest,))
    db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at) VALUES('job','root','completed','t','t')")
    docs = [db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,current_hash,first_seen,last_seen,last_job) "
                       "VALUES('root',?,?,?,'t','t','job')", (name, name, digest)).lastrowid
            for name, digest in (("fuel.png", "a" * 64), ("dining.png", "b" * 64), ("stub.png", "c" * 64), ("bank.pdf", "d" * 64))]
    fuel = db.execute("INSERT INTO receipts(document_id,blob_hash,purchase_date,subtotal_minor,tax_minor,total_minor,currency,review_status,"
                      "review_source,created_at,updated_at) VALUES(?,?,'2026-10-01',3786,0,3786,'USD','needs_review',NULL,'t','t')",
                      (docs[0], "a" * 64)).lastrowid
    dining = db.execute("INSERT INTO receipts(document_id,blob_hash,purchase_date,subtotal_minor,tax_minor,tip_minor,total_minor,currency,"
                        "review_status,review_source,created_at,updated_at) VALUES(?,?,'2026-10-02',5000,400,900,6300,'USD','verified','user','t','t')",
                        (docs[1], "b" * 64)).lastrowid
    for receipt, position, name, amount, category in ((fuel, 1, "PUMP 17", 0, "transportation"), (fuel, 2, "REG UNL", 3567, "transportation"),
                                                      (fuel, 3, "COFFEE", 219, "dining"), (dining, 1, "PASTA", 6300, "dining")):
        item = db.execute("INSERT INTO receipt_items(receipt_id,position,description,line_total_minor,category,review_status) VALUES(?,?,?,?,?,'proposed')",
                          (receipt, position, name, amount, category)).lastrowid
        if amount:
            db.execute("INSERT INTO category_splits(receipt_id,receipt_item_id,category,amount_minor) VALUES(?,?,?,?)", (receipt, item, category, amount))
    income = db.execute("INSERT INTO income_records(document_id,blob_hash,pay_date,period_start,period_end,gross_pay_minor,net_pay_minor,"
                        "gross_pay_ytd_minor,net_pay_ytd_minor,currency,review_status,pay_frequency,created_at,updated_at) "
                        "VALUES(?,?,'2026-07-03','2026-06-15','2026-06-28',250000,191234,3250000,2486042,'USD','verified',26,'t','t')",
                        (docs[2], "c" * 64)).lastrowid
    db.execute("INSERT INTO income_lines(income_record_id,position,description,line_group,category,current_minor,ytd_minor,locator_json) "
               "VALUES(?,1,'Regular','earnings','regular_pay',250000,3250000,'{}')", (income,))
    account = db.execute("INSERT INTO accounts(institution,account_type,display_name,account_last_four,currency,created_at,updated_at) "
                         "VALUES('Synth Bank','checking','Synth Bank checking','6789','USD','t','t')").lastrowid
    statement = db.execute("INSERT INTO statements(account_id,document_id,blob_hash,statement_type,period_start,period_end,opening_balance_minor,"
                           "closing_balance_minor,currency,review_status,created_at,updated_at) "
                           "VALUES(?,?,?,'bank','2026-09-01','2026-09-30',100000,229950,'USD','verified','t','t')",
                           (account, docs[3], "d" * 64)).lastrowid
    for posted, text, amount, kind in (("2026-09-03", "PAYROLL", 250000, "deposit"), ("2026-09-05", "RENT", -120050, "payment")):
        db.execute("INSERT INTO transactions(account_id,statement_id,posted_date,description_raw,amount_minor,currency,transaction_type,origin,"
                   "review_status,source_fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,'USD',?,'extraction','verified',?,'t','t')",
                   (account, statement, posted, text, amount, kind, text))
    return {"fuel": fuel, "dining": dining, "income": income, "statement": statement}


def test_070_document_forms_leaves_existing_records_untouched():
    """SC-11 (FR-13): records read before document forms keep every value; receipt kind and the new details are null
    (not general), nothing is queued, and the ledger health check still passes."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 70:
                db.executescript(script.read_text())
        ids = pre_document_forms(db)
        fuel = ids["fuel"]
        db.commit()
        before = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
                  for table in ("receipts", "receipt_items", "category_splits", "income_records", "income_lines", "statements", "transactions")}
        storage.apply_migrations(db, 69)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        for table, rows in before.items():
            after = [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
            assert [{key: row[key] for key in old} for row, old in zip(after, rows)] == rows, table
            for row in after:
                assert all(row[column] is None for column in DOCUMENT_FORM_COLUMNS.get(table, ())), table
        assert db.execute("SELECT count(*) FROM receipt_items WHERE description='PUMP 17'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM extraction_runs").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM jobs WHERE status<>'completed'").fetchone()[0] == 0
        from home_manager.finance.health import check_ledger
        assert [problem for problem in check_ledger(db) if problem.severity == "error"] == []
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE receipts SET receipt_kind='pharmacy' WHERE id=?", (fuel,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE receipts SET printed_total_minor='8.55' WHERE id=?", (fuel,))
        db.execute("UPDATE receipts SET receipt_kind='fuel',printed_total_minor=855 WHERE id=?", (fuel,))
        assert db.execute("SELECT strict FROM pragma_table_list WHERE name='receipts'").fetchone()[0] == 1
    finally:
        db.close()


def test_070_document_forms_record_view_shows_nothing_new(tmp_path):
    """SC-11's last checkpoint: after the upgrade, the record view of a receipt, pay stub and statement read before it
    shows no receipt kind, no details and no check figures."""
    root = tmp_path / "managed"
    Store(root).close()  # A store, whose database is then replaced by one at version 69.
    for name in ("inventory.sqlite3", "inventory.sqlite3-wal", "inventory.sqlite3-shm"):
        (root / name).unlink(missing_ok=True)
    db = sqlite3.connect(root / "inventory.sqlite3")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 70:
                db.executescript(script.read_text())
        ids = pre_document_forms(db)
        db.commit()
    finally:
        db.close()
    store = Store(root)
    try:
        from home_manager.finance.ledger import Ledger
        ledger = Ledger(store)
        for record_type, record_id in (("receipt", ids["fuel"]), ("receipt", ids["dining"]), ("income_record", ids["income"]),
                                       ("statement", ids["statement"])):
            record = ledger.record(record_type, record_id)
            assert (record.get("receipt_kind"), record["details"], record["checks"]) == (None, None, []), record_type
        assert all(item["details"] is None for item in ledger.record("receipt", ids["fuel"])["items"])
        assert all(line["details"] is None for line in ledger.record("income_record", ids["income"])["lines"])
    finally:
        store.close()


def pre_bill_kinds(db):
    """A library at the last version before bill kinds (070), as read under typed-extraction-v30: a verified phone bill
    and a rent-like bill in Review whose Trash line's type the user corrected. Returns their ids."""
    for digest in ("e" * 64, "f" * 64):
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", (digest,))
    db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at) VALUES('job','root','completed','t','t')")
    phone_doc, rent_doc = (db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,current_hash,first_seen,last_seen,last_job) "
                                      "VALUES('root',?,?,?,'t','t','job')", (name, name, digest)).lastrowid
                           for name, digest in (("phone.png", "e" * 64), ("rent.png", "f" * 64)))
    provider = db.execute("INSERT INTO merchants(canonical_name,normalized_name,created_at,updated_at) VALUES('Acme Wireless','ACME WIRELESS','t','t')").lastrowid
    landlord = db.execute("INSERT INTO merchants(canonical_name,normalized_name,created_at,updated_at) VALUES('Synth Property','SYNTH PROPERTY','t','t')").lastrowid
    ids = {}
    for name, doc, digest, merchant, total, due, issue, status, source, category, lines in (
            ("phone", phone_doc, "e" * 64, provider, 6799, "2026-09-28", "2026-09-05", "verified", "automatic", "phone & internet",
             (("Unlimited", 4000, "phone & internet", "service"), ("Apple TV+", 999, "subscriptions", "subscription"), ("Taxes and fees", 1800, None, "tax_fee"))),
            ("rent", rent_doc, "f" * 64, landlord, 148842, "2026-10-01", None, "needs_review", None, "housing",
             (("Rent", 145000, "housing", "service"), ("Water", 3842, "utilities", "tax_fee")))):
        receipt = db.execute("INSERT INTO receipts(document_id,blob_hash,merchant_id,purchase_date,total_minor,currency,category,recurrence,review_status,"
                             "review_source,validation_json,document_kind,issue_date,due_date,amount_due_minor,account_last_four,created_at,updated_at) "
                             "VALUES(?,?,?,?,?,'USD',?,'monthly',?,?,'[]','bill',?,?,?,'4821','t','t')",
                             (doc, digest, merchant, due, total, category, status, source, issue, due, total + (1200 if name == "phone" else 0))).lastrowid
        for position, (description, amount, line_category, kind) in enumerate(lines, 1):
            item = db.execute("INSERT INTO receipt_items(receipt_id,position,description,line_total_minor,category,category_source,line_kind,review_status) "
                              "VALUES(?,?,?,?,?,'model',?,?)", (receipt, position, description, amount, line_category, kind,
                                                                 "verified" if status == "verified" else "proposed")).lastrowid
            db.execute("INSERT INTO category_splits(receipt_id,receipt_item_id,category,amount_minor) VALUES(?,?,?,?)",
                       (receipt, item, line_category or category, amount))
        ids[name] = receipt
    # The user's type for the Water line ("line_kind:2"), as Ledger.correct_line keeps it.
    db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,resolved_issues_json,created_at) "
               "VALUES('receipt_item',?,'line_kind:2','usage','tax_fee','[]','t')", (ids["rent"],))
    db.execute("UPDATE receipt_items SET line_kind='usage' WHERE receipt_id=? AND position=2", (ids["rent"],))
    return ids


def test_071_bill_kinds_leaves_existing_bills_untouched():
    """SC-49 step 1 (FR-52): bills read before bill kinds keep every value and correction; bill kind and line type are
    null, nothing is read or queued, and the ledger health check still passes."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 71:
                db.executescript(script.read_text())
        ids = pre_bill_kinds(db)
        db.commit()
        before = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
                  for table in ("receipts", "receipt_items", "category_splits", "record_corrections")}
        storage.apply_migrations(db, 70)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        for table, rows in before.items():
            after = [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
            assert len(after) == len(rows) and [{key: row[key] for key in old} for row, old in zip(after, rows)] == rows, table
        assert [tuple(row) for row in db.execute("SELECT id,bill_kind,receipt_kind FROM receipts ORDER BY id")] == [
            (ids["phone"], None, None), (ids["rent"], None, None)]
        assert db.execute("SELECT count(*) FROM receipt_items WHERE line_type IS NOT NULL").fetchone()[0] == 0
        assert db.execute("SELECT line_kind FROM receipt_items WHERE receipt_id=? AND position=2", (ids["rent"],)).fetchone()[0] == "usage"
        assert db.execute("SELECT count(*) FROM extraction_runs").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM jobs WHERE status<>'completed'").fetchone()[0] == 0
        from home_manager.finance.health import check_ledger
        assert [problem for problem in check_ledger(db) if problem.severity == "error"] == []
        for statement in ("UPDATE receipts SET bill_kind='utility' WHERE id=?", "UPDATE receipt_items SET line_type='snacks' WHERE receipt_id=?"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement, (ids["rent"],))
        db.execute("UPDATE receipts SET bill_kind='rent' WHERE id=?", (ids["rent"],))
        db.execute("UPDATE receipt_items SET line_type='utility' WHERE receipt_id=? AND position=2", (ids["rent"],))
        assert db.execute("SELECT strict FROM pragma_table_list WHERE name='receipts'").fetchone()[0] == 1
    finally:
        db.close()


def test_071_bill_kinds_record_view_of_an_old_bill(tmp_path):
    """SC-49 step 1, through the ledger: an old bill's record shows no kind, no details and no line types."""
    root = tmp_path / "managed"
    Store(root).close()
    for name in ("inventory.sqlite3", "inventory.sqlite3-wal", "inventory.sqlite3-shm"):
        (root / name).unlink(missing_ok=True)
    db = sqlite3.connect(root / "inventory.sqlite3")
    try:
        for number, script in MIGRATIONS:
            if number < 71:
                db.executescript(script.read_text())
        ids = pre_bill_kinds(db)
        db.commit()
    finally:
        db.close()
    store = Store(root)
    try:
        from home_manager.finance.ledger import Ledger
        ledger = Ledger(store)
        for name in ("phone", "rent"):
            record = ledger.record("receipt", ids[name])
            assert (record["bill_kind"], record["receipt_kind"], record["details"]) == (None, None, None), name
            assert all(item["line_type"] is None and item["details"] is None for item in record["items"]), name
        assert [item["line_kind"] for item in ledger.record("receipt", ids["rent"])["items"]] == ["service", "usage"]
        assert ledger.record("receipt", ids["phone"])["review_status"] == "verified"
    finally:
        store.close()


def test_the_app_starts_and_explains_a_failed_upgrade(tmp_path, next_step):
    control, managed = tmp_path / "control", tmp_path / "managed"
    manager = Manager(control, ScanLimits(stability_seconds=0))
    try:
        manager.configure(str(managed))
    finally:
        manager.close()
    next_step(f"THIS IS NOT SQL;\nPRAGMA user_version={NEXT};")
    manager = Manager(control, ScanLimits(stability_seconds=0))
    try:
        assert manager.store is None
        assert f"step {NEXT:03d}" in manager.settings()["startup_error"]
    finally:
        manager.close()


def test_072_pdf_import_index_adds_one_derived_table_and_changes_nothing_else():
    """The PDF import index (specs/account-import-pdf): the upgrade from 071 leaves every existing table's rows as they were, sets
    user_version=72 and adds a STRICT table that follows its reading. Nothing is backfilled by the migration."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 72:
                db.executescript(script.read_text())
        pre_document_forms(db)
        db.execute("INSERT INTO parse_runs(id,blob_hash,parser_version,options_json,status,created_at,updated_at) "
                   "VALUES('run1',?,'pdf-pages-v3-layout','{}','succeeded','t','t')", ("d" * 64,))
        db.commit()
        names = [row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        before = {name: db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] for name in names}
        assert "pdf_import_index" not in names and db.execute("PRAGMA user_version").fetchone()[0] == 71
        storage.apply_migrations(db, 71)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST >= 72  # Later steps (073) run too; "== 72" only held while 072 was the newest.
        assert {name: db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] for name in names} == before
        assert db.execute("SELECT count(*) FROM pdf_import_index").fetchone()[0] == 0  # No backfill in the migration.
        assert db.execute("SELECT strict FROM pragma_table_list WHERE name='pdf_import_index'").fetchone()[0] == 1
        assert [row["name"] for row in db.execute("PRAGMA table_info(pdf_import_index)")] == [
            "parse_run_id", "analyzer_version", "transactions_tables", "last_fours_json", "document_currency", "error", "created_at"]
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("INSERT INTO pdf_import_index VALUES('run1',1,1,'{}',NULL,NULL,'t')")
        for row in ("('run1',1,1,'{}',NULL,NULL,'t')", "('missing',1,1,'{}',NULL,NULL,'t')", "('run1',NULL,1,'{}',NULL,NULL,'t')"):
            with pytest.raises(sqlite3.IntegrityError):  # A second row for a reading, a reading that is not there, a missing version.
                db.execute(f"INSERT INTO pdf_import_index VALUES{row}")
        db.execute("DELETE FROM parse_runs WHERE id='run1'")
        assert db.execute("SELECT count(*) FROM pdf_import_index").fetchone()[0] == 0  # ON DELETE CASCADE.
    finally:
        db.close()


def test_073_statement_accounts_sorts_accounts_by_who_made_them_and_runs_again_without_change():
    """specs/statement-accounts FR-08: from 072, accounts a statement or an extraction run points at become 'record' (they wait for Confirm
    unless something confirms them), one a family delivery published becomes 'family', a Record account left empty is removed with what named
    only it, and every other account is the user's. The part after the sort marker changes nothing when it runs again."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 73:
                db.executescript(script.read_text())
        account = "INSERT INTO accounts(id,institution,account_type,display_name,account_last_four,currency,created_at,updated_at) VALUES(?,'SYNTH BANK','checking','SYNTH',?,'USD','t','t')"
        for number in range(1, 7):
            db.execute(account, (number, f"{number:04d}"))
        for number, status, source in ((2, "verified", "automatic"), (5, "verified", "user")):  # Automatic, and confirmed by the user.
            db.execute("INSERT INTO statements(id,account_id,document_id,blob_hash,statement_type,currency,review_status,review_source,created_at,updated_at) "
                       "VALUES(?,?,1,?,'bank','USD',?,?,'t','t')", (number, number, str(number) * 64, status, source))
        db.execute("INSERT INTO financial_evidence_links(record_type,record_id,document_id,blob_hash,parse_run_id,source_key,locator_json,created_at) "
                   "VALUES('statement',2,1,?,NULL,'family:k','{}','t')", ("2" * 64,))
        db.execute("INSERT INTO parse_runs(id,blob_hash,parser_version,options_json,status,created_at,updated_at) VALUES('p',?,'v','{}','succeeded','t','t')", ("9" * 64,))
        db.execute("INSERT INTO extraction_runs(id,document_id,parse_run_id,config_json,prompt_version,status,created_at,updated_at,publication_json) "
                   "VALUES('r',1,'p','{}','v','succeeded','t','t',?)", ('{"record_type":"statement","id":9,"account_id":3}',))
        db.execute("INSERT INTO transaction_imports(id,document_id,blob_hash,account_id,mapping_json,parsed,inserted,duplicates,rejected,issues_json,created_at) "
                   "VALUES('i',1,?,4,'{}',1,1,0,0,'[]','t')", ("8" * 64,))
        db.execute("INSERT INTO category_rules(pattern,category,account_id,created_at,updated_at) VALUES('X','dining',3,'t','t')")
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone()[0] == 72
        storage.apply_migrations(db, 72)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST >= 73
        # 1 hand-made, 2 an automatic statement that a family delivery published, 3 empty but named by a run, 4 an import only,
        # 5 a statement the user confirmed, 6 hand-made.
        assert {row["id"]: row["origin"] for row in db.execute("SELECT id,origin FROM accounts")} == {1: "user", 2: "family", 4: "user", 5: "record", 6: "user"}
        assert db.execute("SELECT count(*) FROM category_rules").fetchone()[0] == 0  # The removed account's rule went with it.
        before = {name: db.execute(f'SELECT * FROM "{name}" ORDER BY 1').fetchall() for name in ("accounts", "statements", "category_rules", "transaction_imports")}
        again = next(script for number, script in MIGRATIONS if number == 73).read_text().split("-- sort:", 1)[1].split("\n", 1)[1]
        db.executescript(again)
        assert {name: db.execute(f'SELECT * FROM "{name}" ORDER BY 1').fetchall() for name in before} == before
    finally:
        db.close()


def test_migration_numbers_are_unique_and_a_new_library_has_every_step(tmp_path):
    """Two branches once both added an 071; the runner applies one script per number, so a new library lacked
    pdf_import_index and every open failed. Each number appears once, and a new library has both 071 and 072."""
    numbers = [number for number, _ in MIGRATIONS]
    assert len(numbers) == len(set(numbers))
    store = Store(tmp_path / "managed")
    try:
        with store.connection() as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
            assert {"bill_kind"} <= {row[1] for row in db.execute("PRAGMA table_info(receipts)")}
            assert {"line_type"} <= {row[1] for row in db.execute("PRAGMA table_info(receipt_items)")}
            assert db.execute("SELECT count(*) FROM pdf_import_index").fetchone()[0] == 0
    finally:
        store.close()


@pytest.mark.parametrize("stopped_after_bill_kinds", [False, True])
def test_a_library_that_applied_the_pdf_import_index_as_071_gets_bill_kinds_and_keeps_its_index(tmp_path, stopped_after_bill_kinds):
    """Before a793fea the PDF import index was step 071, the number bill kinds also took. A library that applied it is at
    71 with pdf_import_index but no bill-kind columns. Its upgrade adds the bill-kind columns, keeps the index rows and ends
    at the latest version, through the same path a start takes. So does a start after an earlier one committed bill kinds'
    071 and stopped before 072."""
    root = tmp_path / "managed"
    root.mkdir()
    (root / ".home-manager-store").write_text("home-manager-store-v1\n", encoding="utf-8")
    db = sqlite3.connect(root / "inventory.sqlite3")
    try:
        for number, script in MIGRATIONS:
            if number < 71:
                db.executescript(script.read_text())
        old_071 = dict(MIGRATIONS)[72].read_text().replace("PRAGMA user_version=72;", "PRAGMA user_version=71;")
        db.executescript(old_071)
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", ("d" * 64,))
        db.execute("INSERT INTO parse_runs(id,blob_hash,parser_version,options_json,status,created_at,updated_at) "
                   "VALUES('run1',?,'pdf-pages-v3-layout','{}','succeeded','t','t')", ("d" * 64,))
        db.execute("INSERT INTO pdf_import_index VALUES('run1',1,1,'{\"4821\": 1}','USD',NULL,'t')")
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone()[0] == 71
        assert "bill_kind" not in {row[1] for row in db.execute("PRAGMA table_info(receipts)")}
        if stopped_after_bill_kinds:
            db.executescript(dict(MIGRATIONS)[71].read_text())
            assert db.execute("PRAGMA user_version").fetchone()[0] == 71
    finally:
        db.close()
    store = Store(root)
    try:
        with store.connection() as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
            assert "bill_kind" in {row[1] for row in db.execute("PRAGMA table_info(receipts)")}
            assert "line_type" in {row[1] for row in db.execute("PRAGMA table_info(receipt_items)")}
            assert [tuple(row) for row in db.execute("SELECT parse_run_id,transactions_tables,last_fours_json,document_currency FROM pdf_import_index")] == [
                ("run1", 1, '{"4821": 1}', "USD")]
    finally:
        store.close()


def test_another_table_named_pdf_import_index_stops_the_upgrade_at_072(tmp_path):
    """Step 072 is skipped only for the index the first 071 created. Any other table by that name stops the upgrade with
    the usual message, at version 71, instead of being taken for the index."""
    root = tmp_path / "managed"
    root.mkdir()
    (root / ".home-manager-store").write_text("home-manager-store-v1\n", encoding="utf-8")
    db = sqlite3.connect(root / "inventory.sqlite3")
    try:
        for number, script in MIGRATIONS:
            if number <= 71:
                db.executescript(script.read_text())
        db.execute("CREATE TABLE pdf_import_index(unrelated TEXT)")
        db.commit()
    finally:
        db.close()
    with pytest.raises(MigrationError) as failure:
        Store(root)
    assert (failure.value.number, failure.value.version) == (72, 71) and "step 072" in str(failure.value)
    assert version_of(root) == 71


def test_075_adds_tax_codes_and_lines_and_changes_no_existing_receipt():
    """Receipt tax codes (docs/money.md "Item categories and splits"): items gain a NULL tax code, receipts a NULL tax source and
    a table of per-code tax lines starts empty. Every column a receipt, item and split already had stays equal."""
    db = sqlite3.connect(":memory:")
    try:
        for number, script in MIGRATIONS:
            if number < 75:
                db.executescript(script.read_text())
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", ("a" * 64,))
        db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at) VALUES('job','root','completed','t','t')")
        document = db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,current_hash,first_seen,last_seen,last_job) "
                              "VALUES('root','r.png','r.png',?,'t','t','job')", ("a" * 64,)).lastrowid
        receipt = db.execute("INSERT INTO receipts(document_id,blob_hash,subtotal_minor,tax_minor,total_minor,currency,review_status,created_at,updated_at) "
                             "VALUES(?,?,5918,274,6192,'USD','verified','t','t')", (document, "a" * 64)).lastrowid
        for position, (total, taxed, category) in enumerate(((429, 0, "groceries"), (4190, 0, "groceries"), (1299, 1, "household supplies")), 1):
            item = db.execute("INSERT INTO receipt_items(receipt_id,position,description,line_total_minor,taxed,category,review_status) "
                              "VALUES(?,?,'x',?,?,?,'verified')", (receipt, position, total, taxed, category)).lastrowid
            db.execute("INSERT INTO category_splits(receipt_id,receipt_item_id,category,amount_minor) VALUES(?,?,?,?)",
                       (receipt, item, category, total + (274 if taxed else 0)))
        db.commit()
        before = {table: db.execute(f"SELECT * FROM {table} ORDER BY id").fetchall() for table in ("receipts", "receipt_items", "category_splits")}
        columns = {table: [row[1] for row in db.execute(f"PRAGMA table_info({table})")] for table in before}
        assert db.execute("PRAGMA user_version").fetchone()[0] == 74
        storage.apply_migrations(db, 74)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        for table, old_rows in before.items():
            old = columns[table]
            after = db.execute(f"SELECT {','.join(old)} FROM {table} ORDER BY id").fetchall()
            assert [tuple(row) for row in after] == [tuple(row) for row in old_rows]
        assert db.execute("SELECT tax_source FROM receipts").fetchall() == [(None,)]
        assert db.execute("SELECT tax_code FROM receipt_items").fetchall() == [(None,)] * 3
        assert db.execute("SELECT count(*) FROM receipt_tax_lines").fetchone()[0] == 0
        # The new table is strict and refuses a tax source or amount of the wrong kind.
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE receipts SET tax_source='guessed'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO receipt_tax_lines(receipt_id,position,code,amount_minor,locator_json) VALUES(?,1,'B','1.73','{}')", (receipt,))
        db.execute("INSERT INTO receipt_tax_lines(receipt_id,position,code,amount_minor,locator_json) VALUES(?,1,'B',173,'{}')", (receipt,))
        db.commit()  # The pragma only takes effect between transactions.
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("DELETE FROM receipts WHERE id=?", (receipt,))  # The lines go with their receipt.
        assert db.execute("SELECT count(*) FROM receipt_tax_lines").fetchone()[0] == 0
    finally:
        db.close()


def test_081_dining_receipts_adds_three_columns_and_changes_nothing_else():
    """X-UPG (specs/dining-receipt-indent D5, FR-08): receipts recorded before the feature keep every column of every row, and the new columns say
    "FR-10 has not applied, no worked-out tip, no kind-change snapshot". The migration is three ALTER TABLE statements."""
    from dining_receipt_fixtures import insert_old_receipts
    from home_manager.finance.health import check_ledger
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 81:
                db.executescript(script.read_text())
        ids = insert_old_receipts(db)
        assert sorted(ids) == ["A", "B", "C", "D", "E", "G", "H"]
        db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,created_at) VALUES('receipt',?,'tip','9.00','8.79','t')", (ids["A"],))
        db.commit()
        tables = ("receipts", "receipt_items", "category_splits", "item_category_memory", "parse_runs", "extraction_runs", "record_corrections")
        before = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")] for table in tables}
        columns_080 = {table: [row["name"] for row in db.execute(f"PRAGMA table_info({table})")] for table in ("receipts", "record_corrections")}
        assert db.execute("PRAGMA user_version").fetchone()[0] == 80
        storage.apply_migrations(db, 80)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        for table, rows in before.items():
            after = [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
            assert [{key: row[key] for key in old} for row, old in zip(after, rows)] == rows and len(after) == len(rows), table
        assert {row["one_category"] for row in db.execute("SELECT one_category FROM receipts")} == {0}
        assert {row["tip_worked_out_json"] for row in db.execute("SELECT tip_worked_out_json FROM receipts")} == {None}
        assert {row["item_categories_json"] for row in db.execute("SELECT item_categories_json FROM record_corrections")} == {None}
        assert [problem for problem in check_ledger(db) if problem.severity == "error"] == []
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE receipts SET one_category=2")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE receipts SET one_category='yes'")
        # Only the three columns were added: every table's column list is its old one plus them. (083 adds receipts.total_from_lines after
        # them, so they are found by name after 080's columns, not as the table's last ones.)
        added = {"receipts": ["one_category", "tip_worked_out_json"], "record_corrections": ["item_categories_json"]}
        for table in ("receipts", "record_corrections"):
            names = [row["name"] for row in db.execute(f"PRAGMA table_info({table})")]
            start = len(columns_080[table])
            assert names[start:start + len(added[table])] == added[table] and names[:start] == columns_080[table]
    finally:
        db.close()


def test_081_the_migration_file_holds_only_alter_table_add_column():
    """C-SL04: no UPDATE, INSERT, DELETE, DROP, CREATE or REPLACE, so no stored money changes at upgrade."""
    script = next(path for number, path in MIGRATIONS if number == 81).read_text()
    code = [line.strip() for line in script.splitlines() if line.strip() and not line.strip().startswith("--")]
    assert [line for line in code if not line.upper().startswith(("ALTER TABLE", "PRAGMA USER_VERSION"))] == []
    assert sum(1 for line in code if line.upper().startswith("ALTER TABLE")) == 3 and all(" ADD COLUMN " in line.upper() for line in code[:-1])


def donation_check_at_081(db, document, blob, record_id, answers='{"a":1}', status="checked"):
    return db.execute("INSERT INTO donation_checks(document_id,blob_hash,record_type,record_id,document_type,extraction_run_id,extraction_version,proposal_json,"
                      "answers_json,source_kind,redactions_json,status,created_at,updated_at) VALUES(?,?,'receipt',?,'receipt','run-1','v1','{\"p\":1}',?,'scan',"
                      "'[{\"page\":1}]',?,'2026-09-01T10:00:00','2026-09-02T11:00:00')", (document, blob, record_id, answers, status)).lastrowid


def test_082_donation_from_review_keeps_every_check_and_adds_bills_and_four_columns():
    """specs/donate-from-viewer P1: the rebuilt table keeps each row column by column; built_from, exported_in and exported_at are NULL (made by hand, in no
    file) and opened_at is created_at; a check of a document in Trash is kept; a bill is now allowed; the foreign keys, uniqueness and STRICT stay."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 82:
                db.executescript(script.read_text())
        blob = "a" * 64
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", (blob,))
        db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at) VALUES('job','r','completed','t','t')")
        for name in ("live.png", "trashed.png"):
            db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,current_hash,first_seen,last_seen,last_job) VALUES('r',?,?,?,'t','t','job')", (name, name, blob))
        db.execute("UPDATE occurrences SET deleted_at='2026-09-03T00:00:00' WHERE relative_path='trashed.png'")
        live = donation_check_at_081(db, 1, blob, 7)
        draft = donation_check_at_081(db, 1, blob, 8, status="draft")
        trashed = donation_check_at_081(db, 2, blob, 9, answers='{"b":2}')
        db.commit()
        before = [dict(row) for row in db.execute("SELECT * FROM donation_checks ORDER BY id")]
        assert db.execute("PRAGMA user_version").fetchone()[0] == 81 and [row["id"] for row in before] == [live, draft, trashed]
        storage.apply_migrations(db, 81)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST
        after = [dict(row) for row in db.execute("SELECT * FROM donation_checks ORDER BY id")]
        assert [{key: row[key] for key in old} for row, old in zip(after, before)] == before and len(after) == 3  # Including the trashed document's check.
        assert [(row["built_from"], row["exported_in"], row["exported_at"]) for row in after] == [(None, None, None)] * 3
        assert [row["opened_at"] for row in after] == ["2026-09-01T10:00:00"] * 3
        newest = db.execute("INSERT INTO donation_checks(document_id,blob_hash,record_type,record_id,document_type,extraction_run_id,extraction_version,proposal_json,answers_json,"
                            "source_kind,status,created_at,updated_at,built_from) VALUES(1,?,'receipt',20,'bill','r','v','{}','{}','native_pdf','draft','t','t','review')", (blob,)).lastrowid
        assert newest == trashed + 1  # The copied ids carry on from the highest one.
        db.execute("DELETE FROM donation_checks WHERE id=?", (newest,))  # AUTOINCREMENT: an id freed by Trash is never given to another check (a late page worker would meet it).
        reused = db.execute("INSERT INTO donation_checks(document_id,blob_hash,record_type,record_id,document_type,extraction_run_id,extraction_version,proposal_json,answers_json,"
                            "source_kind,status,created_at,updated_at) VALUES(1,?,'receipt',21,'receipt','r','v','{}','{}','scan','draft','t','t')", (blob,)).lastrowid
        assert reused == newest + 1
        db.execute("DELETE FROM donation_checks WHERE id=?", (reused,))
        assert "AUTOINCREMENT" in db.execute("SELECT sql FROM sqlite_master WHERE name='donation_checks'").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            db.execute("UPDATE donation_checks SET built_from='x' WHERE id=?", (live,))
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            db.execute("UPDATE donation_checks SET document_type='invoice' WHERE id=?", (live,))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            donation_check_at_081(db, 1, blob, 7)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE donation_checks SET exported_in=x'00' WHERE id=?", (live,))  # STRICT: a blob is not TEXT.
        references = {(row["from"], row["table"], row["to"]) for row in db.execute("PRAGMA foreign_key_list(donation_checks)")}
        assert references == {("document_id", "occurrences", "id"), ("blob_hash", "blobs", "hash")}
        assert db.execute("SELECT strict FROM pragma_table_list WHERE name='donation_checks'").fetchone()[0] == 1
        assert [row["name"] for row in db.execute("PRAGMA index_list(donation_checks)") if row["name"] == "donation_checks_document"] == ["donation_checks_document"]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert not [row for row in db.execute("SELECT name FROM sqlite_master WHERE name='donation_checks_new'")]
    finally:
        db.close()


def test_083_added_lines_adds_two_keys_and_a_flag_and_changes_nothing_else():
    """specs/add-missed-line P1: every line and receipt recorded before keeps every column of every row; added_key is NULL on each line and
    total_from_lines 0 on each receipt (which refuses 2); a key is 32 lower-case hex characters, unique per record by two partial indexes
    (NULLs stay free); the tables are still STRICT and the foreign keys hold."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 83:
                db.executescript(script.read_text())
        blob = "c" * 64
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", (blob,))
        db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at) VALUES('job','r','completed','t','t')")
        for name in ("receipt.png", "stub.png"):
            db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,current_hash,first_seen,last_seen,last_job) VALUES('r',?,?,?,'t','t','job')", (name, name, blob))
        db.execute("INSERT INTO receipts(document_id,blob_hash,purchase_date,total_minor,currency,review_status,created_at,updated_at) VALUES(1,?,'2026-09-24',5000,'USD','verified','t','t')", (blob,))
        receipt = db.execute("SELECT id FROM receipts").fetchone()[0]
        for position, (name, total) in enumerate((("EGGS", 4000), ("SOAP", 1000)), 1):
            db.execute("INSERT INTO receipt_items(receipt_id,position,description,line_total_minor,review_status) VALUES(?,?,?,?,'verified')", (receipt, position, name, total))
        db.execute("INSERT INTO income_records(document_id,blob_hash,pay_date,gross_pay_minor,net_pay_minor,currency,review_status,created_at,updated_at) VALUES(2,?,'2026-09-24',9000,7000,'USD','verified','t','t')", (blob,))
        stub = db.execute("SELECT id FROM income_records").fetchone()[0]
        db.execute("INSERT INTO income_lines(income_record_id,position,description,line_group,category,current_minor,ytd_minor,locator_json) VALUES(?,1,'Regular pay','earnings','salary',9000,9000,'{}')", (stub,))
        db.commit()
        tables = ("receipts", "receipt_items", "income_records", "income_lines")
        before = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")] for table in tables}
        assert db.execute("PRAGMA user_version").fetchone()[0] == 82
        storage.apply_migrations(db, 82)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST >= 83
        for table, rows in before.items():
            after = [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
            assert [{key: row[key] for key in old} for row, old in zip(after, rows)] == rows and len(after) == len(rows), table
        assert {row["added_key"] for row in db.execute("SELECT added_key FROM receipt_items")} == {None}
        assert {row["added_key"] for row in db.execute("SELECT added_key FROM income_lines")} == {None}
        assert {row["total_from_lines"] for row in db.execute("SELECT total_from_lines FROM receipts")} == {0}
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE receipts SET total_from_lines=2")
        for bad in ("a" * 31, "A" * 32, "g" * 32, "a" * 33):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                db.execute("UPDATE receipt_items SET added_key=? WHERE position=1", (bad,))
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                db.execute("UPDATE income_lines SET added_key=? WHERE position=1", (bad,))
        key = "0123456789abcdef" * 2
        db.execute("INSERT INTO receipt_items(receipt_id,position,description,line_total_minor,review_status,added_key) VALUES(?,3,'Bag fee',50,'verified',?)", (receipt, key))
        db.execute("INSERT INTO receipt_items(receipt_id,position,description,line_total_minor,review_status) VALUES(?,4,'Read line',50,'verified')", (receipt,))  # NULL keys stay free.
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            db.execute("INSERT INTO receipt_items(receipt_id,position,description,line_total_minor,review_status,added_key) VALUES(?,5,'Again',50,'verified',?)", (receipt, key))
        db.execute("INSERT INTO income_lines(income_record_id,position,description,line_group,category,locator_json,added_key) VALUES(?,2,'Bonus','earnings','other','{}',?)", (stub, key))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            db.execute("INSERT INTO income_lines(income_record_id,position,description,line_group,category,locator_json,added_key) VALUES(?,3,'Bonus','earnings','other','{}',?)", (stub, key))
        names = {row["name"] for row in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert {"receipt_items_added", "income_lines_added"} <= names
        assert [db.execute("SELECT strict FROM pragma_table_list WHERE name=?", (table,)).fetchone()[0] for table in tables] == [1, 1, 1, 1]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        # Only the columns were added: each table's column list is its old one plus them, last.
        assert [row["name"] for row in db.execute("PRAGMA table_info(receipts)")][-5:] == [
            "total_from_lines", "tax_legend_json", "read_tax_source", "tax_revision", "tax_confirmed_revision"]
        assert [row["name"] for row in db.execute("PRAGMA table_info(receipt_items)")][-3:] == ["added_key", "paid_minor", "read_taxed"]
        assert [row["name"] for row in db.execute("PRAGMA table_info(income_lines)")][-1] == "added_key"
    finally:
        db.close()



def test_084_donation_screenshot_keeps_every_check_and_its_id_counter_and_allows_a_screenshot():
    """Every check is kept column by column (built, exported, opened and a draft alike); the ids carry on above an id freed before the upgrade
    (AUTOINCREMENT's counter is carried over); 'screenshot' is allowed and an unknown source still isn't; the keys, the index and STRICT stay."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 84:
                db.executescript(script.read_text())
        blob = "d" * 64
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", (blob,))
        db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at) VALUES('job','r','completed','t','t')")
        db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,current_hash,first_seen,last_seen,last_job) VALUES('r','a.jpg','a.jpg',?,'t','t','job')", (blob,))
        insert = ("INSERT INTO donation_checks(document_id,blob_hash,record_type,record_id,document_type,extraction_run_id,extraction_version,proposal_json,answers_json,"
                  "source_kind,redactions_json,status,created_at,updated_at,built_from,exported_in,exported_at,opened_at) VALUES(1,?,'receipt',?,'receipt','r','v','{}',"
                  "'{\"a\":1}',?,'[]',?,'t1','t2',?,?,?,?)")
        db.execute(insert, (blob, 1, "phone_photo", "checked", "review", "donation-0123456789ab.zip", "t3", "t4"))
        db.execute(insert, (blob, 2, "scan", "draft", None, None, None, None))
        freed = db.execute(insert, (blob, 3, "native_pdf", "checked", "corrections", None, None, "t5")).lastrowid
        db.execute("DELETE FROM donation_checks WHERE id=?", (freed,))  # Trashed before the upgrade: its id must still never come back.
        db.commit()
        before = [dict(row) for row in db.execute("SELECT * FROM donation_checks ORDER BY id")]
        assert db.execute("PRAGMA user_version").fetchone()[0] == 83 and len(before) == 2
        storage.apply_migrations(db, 83)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST >= 84
        assert [dict(row) for row in db.execute("SELECT * FROM donation_checks ORDER BY id")] == before
        made = db.execute(insert, (blob, 4, "screenshot", "checked", "review", None, None, None)).lastrowid
        assert made == freed + 1
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            db.execute(insert, (blob, 5, "fax", "checked", None, None, None, None))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            db.execute(insert, (blob, 4, "scan", "checked", None, None, None, None))
        references = {(row["from"], row["table"], row["to"]) for row in db.execute("PRAGMA foreign_key_list(donation_checks)")}
        assert references == {("document_id", "occurrences", "id"), ("blob_hash", "blobs", "hash")}
        assert db.execute("SELECT strict FROM pragma_table_list WHERE name='donation_checks'").fetchone()[0] == 1
        assert "donation_checks_document" in {row["name"] for row in db.execute("PRAGMA index_list(donation_checks)")}
        assert not [row for row in db.execute("SELECT name FROM sqlite_master WHERE name='donation_checks_new'")]
        assert [row["name"] for row in db.execute("SELECT name FROM sqlite_sequence")].count("donation_checks") == 1
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        db.close()

def test_083_the_migration_file_holds_only_columns_and_two_indexes():
    """No UPDATE, INSERT, DELETE or DROP: no stored money changes at upgrade."""
    script = next(path for number, path in MIGRATIONS if number == 83).read_text()
    code = [line.strip() for line in script.splitlines() if line.strip() and not line.strip().startswith("--")]
    assert [line for line in code if not line.upper().startswith(("ALTER TABLE", "CREATE UNIQUE INDEX", "PRAGMA USER_VERSION"))] == []
    assert sum(line.upper().startswith("ALTER TABLE") for line in code) == 3 and all(" ADD COLUMN " in line.upper() for line in code if line.upper().startswith("ALTER"))
    assert sum(line.upper().startswith("CREATE UNIQUE INDEX") for line in code) == 2


def test_085_investment_printed_price_adds_one_nullable_column_and_leaves_every_row_as_it_was():
    """specs/pdf-table-engine-investments OD-4: `price_text` on investment_valuations, NULL on every existing row; every other column and row, and the table's STRICT
    shape, stay; a holding's printed price can be stored and read back."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 85:
                db.executescript(script.read_text())
        db.execute("INSERT INTO investment_accounts(kind,name,institution,currency,account_key,source,created_at,updated_at) VALUES('brokerage','B','SYNTH','USD','k','statement','t','t')")
        db.execute("INSERT INTO holdings(account_id,instrument_class,name,holding_key,created_at,updated_at) VALUES(1,'stock','SYNTH GROWTH CO','id:SYGC','t','t')")
        insert = ("INSERT INTO investment_valuations(account_id,holding_id,as_of,value_minor,quantity,price_minor,cost_basis_minor,source,review_status,created_at,updated_at) "
                  "VALUES(1,?,?,?,?,?,?,'statement','proposed','t','t')")
        db.execute(insert, (None, "2026-10-31", 1800000, None, None, None))
        db.execute(insert, (1, "2026-10-31", 300250, "25", 12010, 250000))
        db.commit()
        before = [dict(row) for row in db.execute("SELECT * FROM investment_valuations ORDER BY id")]
        columns = [row["name"] for row in db.execute("PRAGMA table_info(investment_valuations)")]
        assert db.execute("PRAGMA user_version").fetchone()[0] == 84 and "price_text" not in columns
        storage.apply_migrations(db, 84)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST >= 85
        after = [row["name"] for row in db.execute("PRAGMA table_info(investment_valuations)")]
        assert after == [*columns, "price_text"]  # Added last; nothing else changed.
        assert [{key: value for key, value in dict(row).items() if key != "price_text"} for row in db.execute("SELECT * FROM investment_valuations ORDER BY id")] == before
        assert [row["price_text"] for row in db.execute("SELECT price_text FROM investment_valuations ORDER BY id")] == [None, None]
        assert db.execute("SELECT strict FROM pragma_table_list WHERE name='investment_valuations'").fetchone()[0] == 1
        info = {row["name"]: row for row in db.execute("PRAGMA table_info(investment_valuations)")}["price_text"]
        assert (info["type"], info["notnull"], info["dflt_value"]) == ("TEXT", 0, None)
        db.execute("UPDATE investment_valuations SET price_text='23.4567' WHERE id=2")
        assert db.execute("SELECT typeof(price_text),price_text FROM investment_valuations WHERE id=2").fetchone()[:] == ("text", "23.4567")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        db.close()


def test_086_item_paid_adds_one_nullable_magnitude_column_and_leaves_every_row_as_it_was():
    """docs/money.md "Item categories and splits": `paid_minor` on receipt_items, NULL on every existing row (worked out, as before); every other column
    and row stay; it holds a magnitude, so a negative amount is refused."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, script in MIGRATIONS:
            if number < 86:
                db.executescript(script.read_text())
        blob = "c" * 64
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,1,'t')", (blob,))
        db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at) VALUES('job','r','completed','t','t')")
        db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,current_hash,first_seen,last_seen,last_job) VALUES('r','r.png','r.png',?,'t','t','job')", (blob,))
        db.execute("INSERT INTO receipts(document_id,blob_hash,purchase_date,total_minor,currency,review_status,created_at,updated_at) VALUES(1,?,'2026-09-24',5000,'USD','verified','t','t')", (blob,))
        for position, (name, total) in enumerate((("EGGS", 4000), ("SOAP", 1000)), 1):
            db.execute("INSERT INTO receipt_items(receipt_id,position,description,line_total_minor,review_status) VALUES(1,?,?,?,'verified')", (position, name, total))
        db.commit()
        before = [dict(row) for row in db.execute("SELECT * FROM receipt_items ORDER BY id")]
        columns = [row["name"] for row in db.execute("PRAGMA table_info(receipt_items)")]
        assert db.execute("PRAGMA user_version").fetchone()[0] == 85 and "paid_minor" not in columns
        storage.apply_migrations(db, 85)
        assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST >= 86
        assert [row["name"] for row in db.execute("PRAGMA table_info(receipt_items)")] == [*columns, "paid_minor", "read_taxed"]
        assert [{key: value for key, value in dict(row).items() if key not in ("paid_minor", "read_taxed")} for row in db.execute("SELECT * FROM receipt_items ORDER BY id")] == before
        assert [row[0] for row in db.execute("SELECT paid_minor FROM receipt_items ORDER BY id")] == [None, None]
        db.execute("UPDATE receipt_items SET paid_minor=4200 WHERE position=1")
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            db.execute("UPDATE receipt_items SET paid_minor=-1 WHERE position=2")
    finally:
        db.close()


def test_087_tax_evidence_preserves_lines_and_splits_before_first_reread(tmp_path):
    import json

    from conftest import documents_by_name, inbox_scan
    from home_manager.finance.ledger import Ledger
    from receipt_tax_evidence_fixtures import s0
    from test_reconcile_tools import source_of

    store = Store(tmp_path / "managed")
    try:
        inbox_scan(store, {"test.png": b"synthetic receipt"})
        ledger = Ledger(store)
        source = source_of(documents_by_name(store)["test.png"], "extraction:test")
        record = s0()
        for line in record["tax_lines"]:
            line["code"] = "É:#"
        record["tax_lines"][1]["amount_minor"] = None
        rid = ledger.publish_receipt(record, source, "verified")["id"]
        with store.connection() as db:
            published = [row[0] for row in db.execute("SELECT read_key FROM receipt_tax_lines ORDER BY position")]
            assert published == [label.encode().hex() for label in ("É:##1", "É:##2")]
            for trigger, in db.execute("SELECT name FROM sqlite_schema WHERE type='trigger' AND name GLOB 'receipt_*_review_*'").fetchall():
                db.execute(f"DROP TRIGGER {trigger}")
            db.execute("ALTER TABLE receipts DROP COLUMN tax_confirmed_revision")
            db.execute("ALTER TABLE receipts DROP COLUMN tax_revision")
            for column in ("read_key", "read_json", "added_key", "covers_json", "removed"):
                db.execute(f"ALTER TABLE receipt_tax_lines DROP COLUMN {column}")
            db.execute("ALTER TABLE receipts DROP COLUMN tax_legend_json")
            db.execute("ALTER TABLE receipts DROP COLUMN read_tax_source")
            db.execute("ALTER TABLE receipt_items DROP COLUMN read_taxed")
            db.execute("PRAGMA user_version=86")
            db.commit()
            before = [dict(row) for row in db.execute("SELECT * FROM receipt_tax_lines ORDER BY position")]
            splits = [tuple(row) for row in db.execute("SELECT * FROM category_splits ORDER BY id")]
            storage.apply_migrations(db, 86)
            assert db.execute("PRAGMA user_version").fetchone()[0] == LATEST >= 87
            assert splits and [tuple(row) for row in db.execute("SELECT * FROM category_splits ORDER BY id")] == splits
            assert db.execute("SELECT tax_legend_json,read_tax_source FROM receipts").fetchone()[:] == (None, "tax_lines")
            after = db.execute("SELECT * FROM receipt_tax_lines ORDER BY position").fetchall()
            for old, new, ref in zip(before, after, published, strict=True):
                assert {key: new[key] for key in old} == old
                assert new["read_key"] == ref and new["removed"] == 0
                assert new["covers_json"] is new["added_key"] is None
                assert json.loads(new["read_json"]) == {key: old[key] for key in ("code", "rate_text", "taxable_minor", "amount_minor")}
        ledger.correct_item_fields(rid, 1, {"tax_code": "é:#"})
        with store.connection() as db:
            assert db.execute("SELECT taxed,read_taxed FROM receipt_items WHERE position=1").fetchone()[:] == (1, 0)
    finally:
        store.close()


def test_receipt_tax_review_upgrade_retry_and_restart(tmp_path, monkeypatch):
    root = tmp_path / "managed"
    earlier = [step for step in MIGRATIONS if step[0] <= 87]
    script = dict(MIGRATIONS)[88]
    monkeypatch.setattr(storage, "MIGRATIONS", earlier)
    store = Store(root)
    receipt_with_lines(store)
    store.close()
    broken = tmp_path / "088_broken.sql"
    broken.write_text(script.read_text() + "\nINVALID SQL;")
    monkeypatch.setattr(storage, "MIGRATIONS", [*earlier, (88, broken)])
    with pytest.raises(MigrationError) as failure:
        Store(root)
    assert version_of(root) == 87 and readable_database(failure.value.snapshot)
    monkeypatch.setattr(storage, "MIGRATIONS", MIGRATIONS)
    store = Store(root)
    query = "SELECT tax_revision,tax_confirmed_revision FROM receipts ORDER BY id"
    with store.connection() as db:
        assert tuple(db.execute(query).fetchone()) == (0, None)
        db.execute("UPDATE receipts SET tax_confirmed_revision=0")
    store.close()
    store = Store(root)
    try:
        with store.connection() as db:
            assert tuple(db.execute(query).fetchone()) == (0, 0)
            db.execute("UPDATE receipt_items SET tax_code=NULL,description=description,taxed=1,paid_minor=1")
            assert tuple(db.execute(query).fetchone()) == (0, 0)
            db.execute("INSERT INTO receipts(document_id,blob_hash,segment,currency,review_status,created_at,updated_at,tax_confirmed_revision) "
                       "SELECT document_id,blob_hash,1,currency,review_status,created_at,updated_at,0 FROM receipts")
            db.execute("UPDATE receipt_items SET receipt_id=2")
            assert list(map(tuple, db.execute(query))) == [(1, None), (1, None)]
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
    finally:
        store.close()
