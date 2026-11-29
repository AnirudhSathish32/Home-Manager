"""Phase 4: canonical finance storage with exact money, evidence links and review states."""

from decimal import Decimal
from itertools import combinations
import sqlite3

import pytest

from conftest import inbox_scan
from home_manager.core.money import MoneyError, as_decimal_text, decimals_in, format_minor, printed_decimal, to_minor
from home_manager.finance.ledger import Ledger, classify_transaction, normalize_name
from home_manager.library.storage import Store


@pytest.mark.parametrize("text,currency,expected", [
    ("25.00", "USD", 2500), ("-1,234.56", "USD", -123456), ("(45.10)", "USD", -4510), ("45.10-", "USD", -4510),
    ("+2,000.00", "USD", 200000), ("$19.99", "USD", 1999), ("25.00 USD", "usd", 2500), ("€3.50", "EUR", 350),
    ("1200", "JPY", 1200), ("0.1", "USD", 10), (".5", "USD", 50), ("12.345", "KWD", 12345), (7, "USD", 700),
])
def test_money_parses_exactly(text, currency, expected):
    assert to_minor(text, currency) == expected


@pytest.mark.parametrize("text,currency", [
    ("1.234,56", "EUR"), ("12,34", "USD"), ("25.001", "USD"), ("1.5", "JPY"), ("25.00 EUR", "USD"), ("€5", "USD"),
    ("$5", "XYZ"), ("", "USD"), ("abc", "USD"), ("1e3", "USD"), (19.99, "USD"), (True, "USD"), ("5", None),
])
def test_money_rejects_ambiguous_or_lossy_values(text, currency):
    with pytest.raises(MoneyError):
        to_minor(text, currency)


@pytest.mark.parametrize("text", ["abc", "xyz", "ABC", " abc ", "-abc", "(abc)", "$abc"])
def test_letters_alone_are_not_a_number_and_not_a_currency_code(text):
    with pytest.raises(MoneyError, match="not an unambiguous number"):
        to_minor(text, "USD")


def test_a_real_printed_currency_that_differs_is_still_named_as_such():
    with pytest.raises(MoneyError, match="printed currency differs"):
        to_minor("12.00 EUR", "USD")


def _marked(marks, dollar, code):
    """A printed 6291 with the given negative marks: `lead` (-62.91), `after` (a minus after the `$`), `paren` and `trail` (62.91-);
    parentheses wrap the rest, and the currency code sits inside the marks, where to_minor reads it."""
    text = ("-" if "lead" in marks else "") + ("$" if dollar else "") + ("-" if "after" in marks else "") + "62.91" + (" USD" if code else "")
    text = text + "-" if "trail" in marks else text
    return "(" + text + ")" if "paren" in marks else text


MARKS = ("lead", "after", "paren", "trail")
MARK_SETS = [set(marks) for size in range(len(MARKS) + 1) for marks in combinations(MARKS, size)]


CASES = [(marks, dollar, code) for marks in MARK_SETS for dollar in (False, True) for code in (False, True) if dollar or "after" not in marks]


@pytest.mark.parametrize("marks,dollar,code", CASES, ids=["+".join(sorted(marks)) + ("-$" if dollar else "") + ("-code" if code else "") for marks, dollar, code in CASES])
def test_any_negative_mark_makes_an_amount_negative_once(marks, dollar, code):
    """One sign rule (docs/money.md "Money rules"): negative when ANY mark is printed, applied once: `(-62.91)` and `-62.91-` are money out, never
    two marks cancelling. A minus after the `$` needs a `$`."""
    assert to_minor(_marked(marks, dollar, code), "USD") == (-6291 if marks else 6291)


@pytest.mark.parametrize("text,expected", [
    ("(-62.91)", -6291), ("-62.91-", -6291), ("(62.91-)", -6291), ("(+5)", -500), ("(+5.00-)", -500), ("$(-5)", None), ("+5", 500), ("(5)", -500),
    ("-$62.91", -6291), ("-$-62.91", -6291), ("($-62.91-)", -6291), ("-(5)", None)
])
def test_marks_do_not_cancel_and_a_plus_never_cancels_a_minus(text, expected):
    if expected is None:
        with pytest.raises(MoneyError):
            to_minor(text, "USD")
    else:
        assert to_minor(text, "USD") == expected


@pytest.mark.parametrize("text,currency", [
    ("(-1.234,56)", "EUR"), ("-1.5-", "JPY"), ("(-25.001)", "USD"), ("(-25.00 EUR)", "USD"), ("-€5-", "USD"), ("(-$5", "USD"), ("-62.91- USD", "USD"),
])
def test_money_stays_strict_with_negative_marks(text, currency):
    with pytest.raises(MoneyError):
        to_minor(text, currency)


def test_money_arithmetic_has_no_float_drift():
    assert sum(to_minor("0.10", "USD") for _ in range(3)) == to_minor("0.30", "USD")
    assert as_decimal_text(-4510, "USD") == "-45.10" and as_decimal_text(1200, "JPY") == "1200"
    assert format_minor(123456789, "USD") == "1,234,567.89 USD"
    assert decimals_in("2026-08-03 GROCERY MART -1,045.10 bal 12.00") >= {Decimal("1045.10"), Decimal("12")}
    assert printed_decimal("$1,045.10") == Decimal("1045.10") and printed_decimal("10 or 12") is None


def test_merchant_and_transaction_classification_are_deterministic():
    assert normalize_name("Costco Whse #1234, Inc.") == normalize_name("COSTCO WHSE 1234") == "COSTCO WHSE"
    assert classify_transaction("PAYMENT - THANK YOU", 50000, "credit_card") == "payment"
    assert classify_transaction("ONLINE PAYMENT TO CREDIT CARD 7314", -50000, "checking") == "payment"
    assert classify_transaction("ONLINE TRANSFER TO SAVINGS", -10000, "checking") == "transfer"
    assert classify_transaction("PAYMENT TO LANDLORD", -150000, "checking") == "purchase"
    assert classify_transaction("AMAZON MKTPLACE", 2599, "credit_card") == "refund"
    assert classify_transaction("PAYROLL ACME", 200000, "checking") == "deposit"
    assert classify_transaction("MONTHLY SERVICE FEE", -500, "checking") == "fee"


@pytest.fixture
def ledger(tmp_path):
    store = Store(tmp_path / "managed")
    inbox_scan(store, {"export.csv": b"date,amount\n"})
    doc = store.documents()["items"][0]
    try:
        yield Ledger(store), store, {"document_id": doc["id"], "blob_hash": doc["current_hash"], "source_key": "import:test"}
    finally:
        store.close()


def rows(*items):
    return [{"posted_date": date, "description": text, "amount_minor": amount, "currency": "USD", "locator": {"rows": [index]}}
            for index, (date, text, amount) in enumerate(items, 1)]


def test_default_account_names_say_the_type_once(ledger):
    finance, store, _ = ledger
    with store.connection() as db:
        names = [finance.account_in(db, institution, kind, "USD", last_four=last_four)["display_name"]
                 for institution, kind, last_four in (("Household checking", "checking", None), ("Family SAVINGS", "savings", "1234"),
                                                      ("Chase", "checking", None), ("Superchecking", "checking", None),
                                                      ("Visa credit card", "credit_card", None))]
    assert names == ["Household checking", "Family SAVINGS 1234", "Chase Checking", "Superchecking Checking", "Visa credit card"]


def test_database_rejects_float_money_and_full_account_numbers(ledger):
    finance, store, source = ledger
    account = finance.create_account("First Local Bank", "checking", "USD", last_four="4821")
    with store.connection() as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO transactions(account_id,posted_date,description_raw,amount_minor,currency,transaction_type,origin,review_status,source_fingerprint,created_at,updated_at) "
                       "VALUES(?,'2026-08-01','X',12.5,'USD','purchase','manual','proposed','f','t','t')", (account["id"],))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE accounts SET account_last_four='123456789' WHERE id=?", (account["id"],))
    with pytest.raises(ValueError, match="last four"):
        finance.create_account("Other Bank", "checking", "USD", last_four="1234567890")
    assert finance.create_account("First Local Bank", "checking", "USD", last_four="4821")["id"] == account["id"]
    with pytest.raises(ValueError, match="different currency"):
        finance.create_account("First Local Bank", "checking", "EUR", last_four="4821")


def test_equal_entries_stay_distinct_and_reimports_or_second_sources_do_not_double_count(ledger):
    finance, store, source = ledger
    account = finance.create_account("First Local Bank", "checking", "USD")
    first = rows(("2026-08-03", "COFFEE", -450), ("2026-08-03", "COFFEE", -450), ("2026-08-04", "PAYROLL", 200000))
    with store.connection() as db:
        inserted, duplicates = finance.insert_transactions(db, account, first, "import", source)
    assert len(inserted) == 3 and not duplicates
    with store.connection() as db:
        again, duplicates = finance.insert_transactions(db, account, first, "import", source)
    assert not again and duplicates == inserted
    # The same charges described differently by a statement are recognised, not added.
    statement_source = {**source, "source_key": "extraction:statement"}
    with store.connection() as db:
        extra, duplicates = finance.insert_transactions(db, account, rows(("2026-08-03", "COFFEE SHOP #12 SEATTLE", -450),
                                                                         ("2026-08-03", "COFFEE SHOP #12 SEATTLE", -450)), "extraction", statement_source)
    assert not extra and duplicates == inserted[:2]
    with store.connection() as db:
        assert db.execute("SELECT count(*), sum(amount_minor) FROM transactions").fetchone()[:] == (3, 199100)
    evidence = finance.evidence("transaction", inserted[0])
    assert [item["source_key"] for item in evidence] == ["import:test", "extraction:statement"]
    assert evidence[0]["relative_path"] == "export.csv" and evidence[0]["locator"] == {"rows": [1]}


def test_review_is_explicit_and_audited(ledger):
    finance, store, source = ledger
    account = finance.create_account("First Local Bank", "checking", "USD")
    with store.connection() as db:
        [record], _ = finance.insert_transactions(db, account, rows(("2026-08-05", "GROCERY", -1299)), "import", source)
    with pytest.raises(ValueError):
        finance.review("transaction", record, "proposed")
    assert finance.review("transaction", record, "verified", "Matches my bank app.")["review_status"] == "verified"
    finance.review("transaction", record, "rejected")
    assert [(event["previous_status"], event["new_status"]) for event in finance.review_history("transaction", record)] == [
        ("proposed", "verified"), ("verified", "rejected")]
    with pytest.raises(ValueError, match="not found"):
        finance.review("receipt", 999, "verified")
