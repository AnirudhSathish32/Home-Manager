"""Holding corrections after a re-read, in the data layer (specs/pdf-table-engine-investments/test-contract.md SC-183, FR-194, FR-197), slice SL-03: key moves, held
corrections and stable value rows through `Investments.publish_statement`, the unit tests of plan P7.4 and the "Two candidates" variant. The journeys (Extract again
through the real services) are slice SL-05's.

Synthetic data only. Each test publishes readings directly with plain records, so every id, key and correction is asserted from SQL, never from what the code returned.
A holding listed twice in a test is the same statement date (2026-10-31) read again from another file: the account's value is rewritten each time unless decided.
"""

import json

import pytest

from conftest import assert_ledger_healthy, documents_by_name, inbox_scan
from home_manager.finance.investments import HoldingInput, Investments, LotInput, holding_key, holding_name
from home_manager.finance.ledger import normalize_name
from home_manager.library.storage import Store
import investment_engine_fixtures as fx

DATE = "2026-10-31"
NAMES = ("one.png", "two.png", "three.png", "four.png")
HELD = "Your change to {name} (value on 2026-10-31) wasn't applied: this reading doesn't list that holding. Check the holdings and make the change again."


@pytest.fixture
def books(tmp_path):
    store = Store(tmp_path / "managed")
    inbox_scan(store, {name: name.encode() for name in NAMES})
    try:
        yield store, Investments(store), documents_by_name(store)
    finally:
        assert_ledger_healthy(store)
        store.close()


def holding(name, identifier, value, **fields):
    """One reading holding as the normalized record carries it (extraction.investment_rows)."""
    return {"name": name, "identifier": identifier, "instrument_class": "stock", "quantity": None, "value_minor": value, "price_minor": None, "price_text": None,
            "cost_basis_minor": None, "rate_bp": None, "maturity_date": None, "locator": {}, **fields}


def reading(holdings, issues=(), last_four="1111", ending=1800000):
    return {"investment_kind": "brokerage", "institution": "SYNTH BROKERAGE", "account_name": "Brokerage", "last_four": last_four, "value_minor": ending,
            "period_end": DATE, "currency": "USD", "issues": list(issues), "holdings": holdings}


def publish(books, number, holdings, **changes):
    """Publish a reading of the file `NAMES[number]` (a different file is a different hash, as a reissued statement is)."""
    store, investments, docs = books
    doc = docs[NAMES[number]]
    return investments.publish_statement(reading(holdings, **changes), {"document_id": doc["id"], "blob_hash": doc["current_hash"], "run_id": f"run-{number}"})


def rows(store, sql, *args):
    with store.connection() as db:
        return [tuple(row) for row in db.execute(sql, args)]


def holdings_of(store, account_id):
    """{holding id: (key, name, identifier, source)} of the account."""
    return {row[0]: row[1:] for row in rows(store, "SELECT id,holding_key,name,identifier,source FROM holdings WHERE account_id=? ORDER BY id", account_id)}


def value_of(store, holding_id):
    found = rows(store, "SELECT value_minor FROM investment_valuations WHERE holding_id=? AND as_of=? AND source='statement'", holding_id, DATE)
    return found[0][0] if found else None


def issues_of(store, account_id):
    return json.loads(rows(store, "SELECT validation_json FROM investment_valuations WHERE account_id=? AND holding_id IS NULL AND as_of=?", account_id, DATE)[0][0])


def corrections(store, holding_id=None):
    return rows(store, "SELECT record_id,field,value,previous FROM record_corrections WHERE record_type='holding' AND (? IS NULL OR record_id=?) ORDER BY id", holding_id, holding_id)


def id_of(store, account_id, key):
    return rows(store, "SELECT id FROM holdings WHERE account_id=? AND holding_key=?", account_id, key)[0][0]


def key_of(name, identifier=None):
    """A holding's key by the code's own rule (the normalizer is not re-typed here)."""
    return holding_key({"name": name, "identifier": identifier})


def correct(investments, holding_id, text):
    investments.correct_holding(holding_id, "value", text, as_of=DATE)


# === FR-194 (a): the same holding under the other key ========================================================================

def test_unit_a_holding_read_without_its_ticker_keeps_its_id_corrections_and_lots_when_a_later_reading_prints_it(books):
    store, investments, _ = books
    first = publish(books, 0, [holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000), holding("SYNTH GROWTH CO", None, 300250)])
    account_id = first["account_id"]
    growth = id_of(store, account_id, key_of("SYNTH GROWTH CO"))
    correct(investments, growth, "3000.00")
    investments.add_lot(growth, LotInput(acquired_date="2025-01-15", quantity="25", cost="2500.00"))
    before = (corrections(store), rows(store, "SELECT id,holding_id,acquired_date,quantity,cost_minor FROM tax_lots"))
    second = publish(books, 1, [holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000), holding("SYNTH GROWTH CO", "SYGC", 300250)])
    assert second["held"] == [] and second["status"] == "published"
    found = holdings_of(store, account_id)
    assert len(found) == 2 and found[growth] == ("id:SYGC", "SYNTH GROWTH CO", "SYGC", "statement")  # The same row, under the new key.
    assert value_of(store, growth) == 300000  # The correction wins over the printed 3,002.50.
    assert (corrections(store), rows(store, "SELECT id,holding_id,acquired_date,quantity,cost_minor FROM tax_lots")) == before
    [view] = [view for view in investments.get(account_id)["holdings"] if view["id"] == growth]
    assert (view["identifier"], len(view["lots"])) == ("SYGC", 1)  # Its lot is still its own.
    assert issues_of(store, account_id) == []
    # Extract again on the unchanged reading changes nothing (FR-197).
    publish(books, 1, [holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000), holding("SYNTH GROWTH CO", "SYGC", 300250)])
    assert holdings_of(store, account_id) == found and value_of(store, growth) == 300000 and corrections(store) == before[0]


def test_unit_a_holding_read_with_its_ticker_and_then_without_keeps_its_id_and_correction(books):
    """G5: the reverse move matches a stored identified holding by its normalized name."""
    store, investments, _ = books
    account_id = publish(books, 0, [holding("SYNTH GROWTH CO", "SYGC", 300250)])["account_id"]
    growth = id_of(store, account_id, "id:SYGC")
    correct(investments, growth, "3000.00")
    result = publish(books, 1, [holding("SYNTH GROWTH CO", None, 300250)])
    assert result["held"] == []
    assert holdings_of(store, account_id) == {growth: (key_of("SYNTH GROWTH CO"), "SYNTH GROWTH CO", None, "statement")}
    assert value_of(store, growth) == 300000 and len(corrections(store, growth)) == 1


def test_unit_a_key_move_applies_on_every_reading_date_but_terms_only_from_the_newest(books):
    """FR-194 (a) holds "on every reading date": an older statement moves the key too, and, as today, leaves the terms alone."""
    store, investments, docs = books
    account_id = publish(books, 0, [holding("SYNTH BANK CD", None, 500000, instrument_class="cd", rate_bp=400)])["account_id"]
    cd = id_of(store, account_id, key_of("SYNTH BANK CD"))
    older = {**reading([holding("SYNTH BANK CD", "CD123", 480000, instrument_class="cd", rate_bp=250)]), "period_end": "2026-09-30"}
    doc = docs[NAMES[1]]
    result = investments.publish_statement(older, {"document_id": doc["id"], "blob_hash": doc["current_hash"], "run_id": "older"})
    assert result["status"] == "history"
    with store.connection() as db:
        assert tuple(db.execute("SELECT holding_key,identifier,rate_bp FROM holdings WHERE id=?", (cd,)).fetchone()) == ("id:CD123", "CD123", 400)


def test_unit_two_reading_holdings_of_one_name_one_exact_one_new_move_nothing(books):
    store, investments, _ = books
    account_id = publish(books, 0, [holding("SYNTH GROWTH CO", "SYGC", 300250)])["account_id"]
    growth = id_of(store, account_id, "id:SYGC")
    correct(investments, growth, "3000.00")
    publish(books, 1, [holding("SYNTH GROWTH CO", "SYGC", 300250), holding("SYNTH GROWTH CO", None, 100000)])
    found = holdings_of(store, account_id)
    assert len(found) == 2 and found[growth] == ("id:SYGC", "SYNTH GROWTH CO", "SYGC", "statement")  # The exact match is not taken over by the unidentified one.
    [new] = [key for key in found if key != growth]
    assert found[new][:3] == (key_of("SYNTH GROWTH CO"), "SYNTH GROWTH CO", None)
    assert (value_of(store, growth), value_of(store, new)) == (300000, 100000)


def test_unit_two_unmatched_reading_holdings_competing_for_one_stored_holding_move_nothing(books):
    """One stored holding, two reading holdings that could each be it: it would be arbitrary which one's value takes the correction, so neither takes it over."""
    store, investments, _ = books
    account_id = publish(books, 0, [holding("SYNTH GROWTH CO", None, 300250)])["account_id"]
    growth = id_of(store, account_id, key_of("SYNTH GROWTH CO"))
    correct(investments, growth, "3000.00")
    result = publish(books, 1, [holding("SYNTH GROWTH CO", "SYGC", 200000), holding("SYNTH GROWTH CO", "SYGX", 100000)])
    found = holdings_of(store, account_id)
    assert len(found) == 3 and found[growth][0] == key_of("SYNTH GROWTH CO")  # Still under its own key, not re-keyed to either.
    assert value_of(store, growth) is None and result["held"] == [HELD.format(name="SYNTH GROWTH CO")]  # Held, not applied to either.
    assert sorted(value_of(store, other) for other in found if other != growth) == [100000, 200000]


def test_unit_a_hand_entered_cd_and_a_confirmation_holding_of_the_same_name_are_never_moved(books):
    store, investments, _ = books
    account_id = publish(books, 0, [holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000)])["account_id"]
    investments.add_holding(account_id, HoldingInput(name="SYNTH BANK CD", instrument_class="cd", principal="5000.00", issue_date="2026-03-31", annual_rate_percent="4.5"))
    with store.connection() as db:  # A confirmation's holding: it prints a CUSIP, as a trade confirmation does.
        db.execute("INSERT INTO holdings(account_id,holding_key,instrument_class,name,identifier,source,created_at,updated_at) VALUES(?,?,?,?,?,'confirmation','t','t')",
                   (account_id, "id:912828XY1", "treasury_note", "US TREASURY NOTE", "912828XY1"))
    before = holdings_of(store, account_id)
    [manual] = [key for key, found in before.items() if found[3] == "manual"]
    [confirmed] = [key for key, found in before.items() if found[3] == "confirmation"]
    publish(books, 1, [holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000), holding("SYNTH BANK CD", "CD123", 500000, instrument_class="cd"),
                       holding("US TREASURY NOTE", None, 998750, instrument_class="treasury_note")])
    found = holdings_of(store, account_id)
    assert found[manual] == before[manual] and found[confirmed] == before[confirmed]  # Neither changed key, identifier or name.
    assert sorted(found[key][:3] for key in found if key not in before) == [("id:CD123", "SYNTH BANK CD", "CD123"), (key_of("US TREASURY NOTE"), "US TREASURY NOTE", None)]
    assert value_of(store, manual) is None and value_of(store, confirmed) is None  # No value was written onto either.


def test_two_candidates_means_no_move_and_both_corrections_are_held(books):
    """SC-183 "Two candidates": a published account with `id:SYGC` and `id:SYGX`, both named SYNTH GROWTH CO and corrected; a reading that lists the name with no
    identifier is a new holding (name key), neither re-keyed, and both corrections are held."""
    store, investments, _ = books
    account_id = publish(books, 0, [holding("SYNTH GROWTH CO", "SYGC", 300250), holding("SYNTH GROWTH CO", "SYGX", 100500)])["account_id"]
    sygc, sygx = id_of(store, account_id, "id:SYGC"), id_of(store, account_id, "id:SYGX")
    correct(investments, sygc, "3000.00")
    correct(investments, sygx, "1000.00")
    saved = corrections(store)
    result = publish(books, 1, [holding("SYNTH GROWTH CO", None, 250000)])
    found = holdings_of(store, account_id)
    assert len(found) == 3 and found[sygc][0] == "id:SYGC" and found[sygx][0] == "id:SYGX"  # Neither re-keyed.
    [new] = [key for key in found if key not in (sygc, sygx)]
    assert (found[new][:3], value_of(store, new)) == ((key_of("SYNTH GROWTH CO"), "SYNTH GROWTH CO", None), 250000)  # The printed value.
    assert (value_of(store, sygc), value_of(store, sygx)) == (None, None)
    assert result["held"] == [HELD.format(name="SYNTH GROWTH CO")] * 2 and issues_of(store, account_id) == result["held"]
    assert corrections(store) == saved


# === A holding's name keeps its numbers (docs/money.md "Corrections") ======================================================

OLD_2045 = "name:TARGET DATE FUND"  # What a library written before names kept their numbers stored for "Target Date 2045 Fund" (ledger.normalize_name).


def test_names_that_differ_only_in_digits_are_two_holdings_with_their_own_values(books):
    store, _, _ = books
    account_id = publish(books, 0, [holding("Target Date 2045 Fund", None, 700000, instrument_class="mutual_fund"),
                                    holding("Target Date 2050 Fund", None, 450000, instrument_class="mutual_fund")])["account_id"]
    found = holdings_of(store, account_id)
    assert sorted(found.values()) == [("name:TARGET DATE 2045 FUND", "Target Date 2045 Fund", None, "statement"),
                                      ("name:TARGET DATE 2050 FUND", "Target Date 2050 Fund", None, "statement")]
    assert sorted(value_of(store, key) for key in found) == [450000, 700000]
    assert key_of("Target Date 2045 Fund") != key_of("Target Date 2050 Fund")


def test_key_moves_never_pairs_a_2045_reading_holding_with_a_stored_2050_holding(books):
    """A reading that prints a ticker for the 2045 fund must not take the stored ticker-less 2050 holding because their names differ only in digits."""
    store, _, _ = books
    account_id = publish(books, 0, [holding("Target Date 2050 Fund", None, 450000, instrument_class="mutual_fund")])["account_id"]
    stored = id_of(store, account_id, key_of("Target Date 2050 Fund"))
    reading_holdings = [holding("Target Date 2045 Fund", "TDF45", 700000, instrument_class="mutual_fund")]
    with store.connection() as db:
        assert Investments.key_moves(db, account_id, reading_holdings, [None]) == {}
    publish(books, 1, reading_holdings)
    found = holdings_of(store, account_id)
    assert found[stored] == (key_of("Target Date 2050 Fund"), "Target Date 2050 Fund", None, "statement") and len(found) == 2
    # The same name with its ticker still moves, as before.
    with store.connection() as db:
        assert Investments.key_moves(db, account_id, [holding("Target Date 2050 Fund", "TDF50", 450000)], [None]) == {0: stored}


def old_form_library(books):
    """An account written by the earlier code: one holding "Target Date 2045 Fund" under `name:TARGET DATE FUND`, with an older value, a correction and a lot."""
    store, investments, docs = books
    older = {**reading([holding("Target Date 2045 Fund", None, 650000, instrument_class="mutual_fund")]), "period_end": "2026-09-30"}
    doc = docs[NAMES[2]]
    account_id = investments.publish_statement(older, {"document_id": doc["id"], "blob_hash": doc["current_hash"], "run_id": "older"})["account_id"]
    publish(books, 0, [holding("Target Date 2045 Fund", None, 700000, instrument_class="mutual_fund")])
    [fund] = holdings_of(store, account_id)
    with store.connection() as db:
        db.execute("UPDATE holdings SET holding_key=? WHERE id=?", (OLD_2045, fund))
    assert OLD_2045 == "name:" + normalize_name("Target Date 2045 Fund")
    correct(investments, fund, "7100.00")
    investments.add_lot(fund, LotInput(acquired_date="2025-02-01", quantity="40", cost="6000.00"))
    return account_id, fund


def test_an_old_form_key_moves_to_the_new_form_on_the_next_reading_keeping_id_history_and_correction(books):
    store, investments, _ = books
    account_id, fund = old_form_library(books)
    history = rows(store, "SELECT id,as_of,value_minor FROM investment_valuations WHERE holding_id=? ORDER BY as_of", fund)
    saved = (corrections(store), rows(store, "SELECT id,holding_id,acquired_date,quantity,cost_minor FROM tax_lots"))
    result = publish(books, 1, [holding("Target Date 2045 Fund", None, 700000, instrument_class="mutual_fund")])
    assert result["held"] == []
    assert holdings_of(store, account_id) == {fund: ("name:TARGET DATE 2045 FUND", "Target Date 2045 Fund", None, "statement")}  # The same row, the new key.
    assert value_of(store, fund) == 710000  # The correction still applies.
    assert [row[:2] for row in rows(store, "SELECT id,as_of,value_minor FROM investment_valuations WHERE holding_id=? ORDER BY as_of", fund)] == [row[:2] for row in history]
    assert (corrections(store), rows(store, "SELECT id,holding_id,acquired_date,quantity,cost_minor FROM tax_lots")) == saved
    [view] = [view for view in investments.get(account_id)["holdings"] if view["id"] == fund]
    assert len(view["lots"]) == 1


def test_an_old_form_holding_that_the_next_reading_shows_as_two_funds_does_not_move(books):
    store, _, _ = books
    account_id, old = old_form_library(books)
    saved = corrections(store)
    result = publish(books, 1, [holding("Target Date 2045 Fund", None, 700000, instrument_class="mutual_fund"),
                                holding("Target Date 2050 Fund", None, 450000, instrument_class="mutual_fund")])
    found = holdings_of(store, account_id)
    assert len(found) == 3 and found[old] == (OLD_2045, "Target Date 2045 Fund", None, "statement")  # The merged one is left as it was.
    new = {found[key][1]: key for key in found if key != old}
    assert sorted(found[key][0] for key in new.values()) == ["name:TARGET DATE 2045 FUND", "name:TARGET DATE 2050 FUND"]
    assert (value_of(store, new["Target Date 2045 Fund"]), value_of(store, new["Target Date 2050 Fund"])) == (700000, 450000)  # The printed values: no correction.
    assert value_of(store, old) is None and corrections(store) == saved and corrections(store, old) and not corrections(store, new["Target Date 2045 Fund"])
    assert result["held"] == [HELD.format(name="Target Date 2045 Fund")]


def confirm(books, number, name, identifier=None, action="buy"):
    """Publish a purchase confirmation of one fund, as the same account as `reading` (institution, last four, currency)."""
    _, investments, docs = books
    doc = docs[NAMES[number]]
    trade = {"action": action, "name": name, "identifier": identifier, "instrument_class": "mutual_fund", "amount_minor": 100000, "quantity": "10"}
    record = {"institution": "SYNTH BROKERAGE", "account_name": "Brokerage", "last_four": "1111", "currency": "USD", "trade_date": "2026-11-03", "issues": [], "trades": [trade]}
    return investments.publish_confirmation(record, {"document_id": doc["id"], "blob_hash": doc["current_hash"], "run_id": f"confirm-{number}"})


def test_a_confirmation_finds_a_holding_stored_under_its_old_name_key_and_moves_the_key(books):
    store, investments, _ = books
    account_id, fund = old_form_library(books)
    assert confirm(books, 1, "Target Date 2045 Fund")["status"] == "published"
    assert holdings_of(store, account_id) == {fund: ("name:TARGET DATE 2045 FUND", "Target Date 2045 Fund", None, "statement")}  # The same row, the new key.
    assert rows(store, "SELECT holding_id FROM investment_events WHERE event_type='buy'") == [(fund,)]
    [view] = [view for view in investments.get(account_id)["holdings"] if view["id"] == fund]
    assert len(view["lots"]) == 1 and corrections(store, fund)  # Its lot and its correction are kept.


def test_a_confirmation_of_a_fund_that_differs_in_digits_does_not_take_the_old_name_key_holding(books):
    store, _, _ = books
    account_id, fund = old_form_library(books)
    assert confirm(books, 1, "Target Date 2050 Fund")["status"] == "published"
    found = holdings_of(store, account_id)
    assert len(found) == 2 and found[fund] == (OLD_2045, "Target Date 2045 Fund", None, "statement")  # The old holding is untouched.
    [new] = [key for key in found if key != fund]
    assert found[new] == ("name:TARGET DATE 2050 FUND", "Target Date 2050 Fund", None, "confirmation")
    assert rows(store, "SELECT holding_id FROM investment_events WHERE event_type='buy'") == [(new,)]


def test_a_confirmation_never_takes_or_revives_an_archived_old_name_key_holding(books):
    store, _, _ = books
    account_id, fund = old_form_library(books)
    with store.connection() as db:
        db.execute("UPDATE holdings SET archived_at='2026-11-01T00:00:00Z' WHERE id=?", (fund,))
    assert confirm(books, 1, "Target Date 2045 Fund")["status"] == "published"
    found = holdings_of(store, account_id)
    assert len(found) == 2 and found[fund] == (OLD_2045, "Target Date 2045 Fund", None, "statement")  # Still under its old key.
    assert rows(store, "SELECT archived_at FROM holdings WHERE id=?", fund) == [("2026-11-01T00:00:00Z",)]
    [new] = [key for key in found if key != fund]
    assert found[new][0] == "name:TARGET DATE 2045 FUND" and rows(store, "SELECT holding_id FROM investment_events WHERE event_type='buy'") == [(new,)]


def test_a_rate_in_a_holdings_name_is_not_part_of_its_identity():
    assert holding_name("Insured Deposit 4.10%") == holding_name("Insured Deposit 3.95%") == holding_name("Insured Deposit 4 %") == "INSURED DEPOSIT"
    assert holding_name("Insured Deposit 4%") == holding_name("Insured Deposit .5%") == "INSURED DEPOSIT"
    assert holding_name("Target Date 2045 Fund") != holding_name("Target Date 2050 Fund")
    assert holding_name("Ally CD 4.10% due 2027-03-31") != holding_name("Ally CD 4.50% due 2028-03-31")
    assert holding_name("Ally CD 4.10% due 2027-03-31") == holding_name("Ally CD 4.50% due 2027-03-31") == "ALLY CD DUE 2027 03 31"


def test_a_cash_sweep_whose_printed_rate_changes_stays_one_holding(books):
    store, _, _ = books
    first = publish(books, 0, [holding("Insured Deposit 4.10%", None, 500000, instrument_class="cash")])
    account_id = first["account_id"]
    [(sweep, *_)] = holdings_of(store, account_id).items()
    publish(books, 1, [holding("Insured Deposit 3.95%", None, 520000, instrument_class="cash")])
    assert list(holdings_of(store, account_id)) == [sweep]  # One holding, the same id.
    assert value_of(store, sweep) == 520000


def test_funds_and_cds_that_differ_in_more_than_a_rate_stay_two_holdings(books):
    store, _, _ = books
    account_id = publish(books, 0, [holding("Target Date 2045 Fund", None, 700000, instrument_class="mutual_fund"),
                                    holding("Target Date 2050 Fund", None, 450000, instrument_class="mutual_fund"),
                                    holding("Ally CD 4.10% due 2027-03-31", None, 1000000, instrument_class="cd"),
                                    holding("Ally CD 4.50% due 2028-03-31", None, 2000000, instrument_class="cd")])["account_id"]
    assert len(holdings_of(store, account_id)) == 4


def test_an_old_form_holding_whose_name_prints_a_rate_moves_when_the_rate_changes(books):
    store, _, _ = books
    account_id = publish(books, 0, [holding("Target Date 2045 Fund 4.10%", None, 700000, instrument_class="mutual_fund")])["account_id"]
    [fund] = holdings_of(store, account_id)
    with store.connection() as db:
        db.execute("UPDATE holdings SET holding_key=? WHERE id=?", ("name:" + normalize_name("Target Date 2045 Fund 4.10%"), fund))
    assert holdings_of(store, account_id)[fund][0] == OLD_2045
    publish(books, 1, [holding("Target Date 2045 Fund 3.95%", None, 710000, instrument_class="mutual_fund")])
    assert list(holdings_of(store, account_id)) == [fund] and holdings_of(store, account_id)[fund][0] == "name:TARGET DATE 2045 FUND"
    assert value_of(store, fund) == 710000


def test_merchant_normalize_name_still_strips_store_numbers():
    assert normalize_name("Synth Grocer #45 Inc") == "SYNTH GROCER"
    assert normalize_name("SYNTH GROCER 0123") == normalize_name("Synth Grocer 77") == "SYNTH GROCER"
    assert normalize_name("Target Date 2045 Fund") == "TARGET DATE FUND"


# === FR-194 (b): held corrections ============================================================================================

def test_unit_a_correction_on_a_holding_the_reading_no_longer_lists_is_held_kept_and_applied_again_when_it_is_listed(books):
    store, investments, _ = books
    brok = [holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000), holding("SYNTH GROWTH CO", "SYGC", 300250), holding("Cash & Sweep", None, 142394, instrument_class="cash")]
    account_id = publish(books, 0, brok)["account_id"]
    growth = id_of(store, account_id, "id:SYGC")
    correct(investments, growth, "3000.00")
    saved = corrections(store)
    # A reissued reading without SYGC: the issue, the correction kept, the holding kept, nothing carries its value.
    sold = publish(books, 1, [brok[0], holding("Cash & Sweep", None, 442644, instrument_class="cash")])
    assert sold["held"] == [HELD.format(name="SYNTH GROWTH CO")]
    assert issues_of(store, account_id) == sold["held"] and holdings_of(store, account_id)[growth][0] == "id:SYGC"
    assert value_of(store, growth) is None and 300000 not in [value_of(store, key) for key in holdings_of(store, account_id)]
    assert corrections(store) == saved
    # The record's own issues come first, the held ones after them.
    again = publish(books, 2, [brok[0], holding("Cash & Sweep", None, 442644, instrument_class="cash")], issues=["Holdings add up to 14,997.50, but the ending value is 18,000.00."])
    assert issues_of(store, account_id) == ["Holdings add up to 14,997.50, but the ending value is 18,000.00.", *again["held"]] and len(again["held"]) == 1
    # A later reading lists it again: the correction applies and the issue goes.
    listed = publish(books, 3, brok)
    assert listed["held"] == [] and issues_of(store, account_id) == []
    assert value_of(store, growth) == 300000 and corrections(store) == saved


def test_unit_a_correction_never_lands_on_another_holding(books):
    store, investments, _ = books
    account_id = publish(books, 0, [holding("SYNTH GROWTH CO", "SYGC", 300250), holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000)])["account_id"]
    other = publish(books, 0, [holding("SYNTH GROWTH CO", "SYGC", 300250)], last_four="2222", ending=300250)["account_id"]  # Another account, same names.
    growth, other_growth = id_of(store, account_id, "id:SYGC"), id_of(store, other, "id:SYGC")
    assert growth != other_growth
    correct(investments, growth, "3000.00")
    # SYGC is gone and a lookalike (different ticker, same name) and the other holding are listed: none of them takes its correction.
    result = publish(books, 1, [holding("SYNTH GROWTH CO", "SYGX", 120000), holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000)])
    assert result["held"] == [HELD.format(name="SYNTH GROWTH CO")]
    found = holdings_of(store, account_id)
    [lookalike] = [key for key, row in found.items() if row[0] == "id:SYGX"]
    assert lookalike != growth and found[growth][0] == "id:SYGC"
    assert (value_of(store, lookalike), value_of(store, growth), value_of(store, id_of(store, account_id, "id:SYMX"))) == (120000, None, 1000000)
    assert value_of(store, other_growth) == 300250 and corrections(store, other_growth) == []  # The other account's holding is untouched.
    assert [row[0] for row in corrections(store)] == [growth]


def test_unit_a_held_correction_on_a_holding_entered_by_hand_does_not_exist_and_one_on_a_statement_holding_of_another_date_is_not_held(books):
    """Only a `value <date>` correction of this reading's date is held, and only on a holding read from a statement or confirmation."""
    store, investments, _ = books
    account_id = publish(books, 0, [holding("SYNTH GROWTH CO", "SYGC", 300250), holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000)])["account_id"]
    growth = id_of(store, account_id, "id:SYGC")
    investments.correct_holding(growth, "rate", "3.5")  # Not a value correction: nothing to hold.
    investments.add_holding(account_id, HoldingInput(name="SYNTH BANK CD", instrument_class="cd", principal="5000.00", issue_date="2026-03-31"))
    result = publish(books, 1, [holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000)])
    assert result["held"] == [] and issues_of(store, account_id) == []


# === FR-197 (D-P7) and the decided statement ==================================================================================

def test_unit_a_second_identical_publish_keeps_every_value_row_id_and_created_at(books):
    store, investments, _ = books
    brok = [holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000, quantity="40", price_minor=25000, cost_basis_minor=800000),
            holding("SYNTH BOND INDEX FUND", "SYBX", 357356, quantity="152.347", price_minor=2346, price_text="23.4567"), holding("Cash & Sweep", None, 142394)]
    account_id = publish(books, 0, brok)["account_id"]
    with store.connection() as db:  # An old stamp, so an unchanged one can't be a coincidence of the clock.
        db.execute("UPDATE investment_valuations SET created_at='2026-01-01T00:00:00+00:00'")
    sql = "SELECT id,holding_id,as_of,value_minor,quantity,price_minor,price_text,cost_basis_minor,source,review_status,created_at FROM investment_valuations ORDER BY id"
    first = rows(store, sql)
    assert len(first) == 4 and {row[10] for row in first} == {"2026-01-01T00:00:00+00:00"}
    publish(books, 1, brok)
    assert rows(store, sql) == first  # The same ids, created_at and numbers; the run and document are the new file's.
    assert [row[0] for row in rows(store, "SELECT id FROM holdings WHERE account_id=? ORDER BY id", account_id)] == [row[1] for row in first if row[1]]
    # A changed number is written in place too.
    publish(books, 2, [{**brok[0], "value_minor": 1100000}, *brok[1:]])
    changed = rows(store, sql)
    assert [row[0] for row in changed] == [row[0] for row in first] and [row[3] for row in changed if row[1]][:1] != [row[3] for row in first if row[1]][:1]
    assert {row[10] for row in changed} == {"2026-01-01T00:00:00+00:00"}


def test_unit_a_decided_statement_is_never_rewritten_so_kept_reviewed_writes_nothing(books):
    store, investments, docs = books
    brok = [holding("SYNTH GROWTH CO", None, 300250), holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000)]
    first = publish(books, 0, brok)
    account_id = first["account_id"]
    correct(investments, id_of(store, account_id, key_of("SYNTH GROWTH CO")), "3000.00")
    investments.review(first["id"], "verified")
    tables = ("holdings", "investment_valuations", "record_corrections", "investment_events", "investment_accounts")
    snapshot = lambda: {table: rows(store, f"SELECT * FROM {table} ORDER BY 1") for table in tables}  # noqa: E731
    before = snapshot()
    # The same file again, and a reading of it that would have moved a key (the ticker is printed now) and dropped a holding: both change nothing.
    for holdings in (brok, [holding("SYNTH GROWTH CO", "SYGC", 300250)]):
        result = publish(books, 0, holdings)
        assert result["status"] == "kept_reviewed" and "held" not in result
        assert snapshot() == before


# === FR-188 storage ===========================================================================================================

def test_unit_the_printed_price_is_stored_beside_the_rounded_one_and_sent_with_each_holding(books):
    store, investments, _ = books
    bond = holding("SYNTH BOND INDEX FUND", "SYBX", 357356, quantity="152.347", price_minor=2346, price_text="23.4567", instrument_class="mutual_fund")
    etf = holding("SYNTH TOTAL MARKET ETF", "SYMX", 1000000, quantity="40", price_minor=25000, instrument_class="etf")
    account_id = publish(books, 0, [bond, etf, holding("Cash & Sweep", None, 142394, instrument_class="cash")])["account_id"]
    sent = {view["identifier"]: view for view in investments.get(account_id)["holdings"]}
    assert (sent["SYBX"]["price_text"], sent["SYBX"]["price"]["display"]) == ("23.4567", "23.46 USD")
    assert (sent["SYMX"]["price_text"], sent["SYMX"]["price"]["display"]) == (None, "250.00 USD")
    assert [view["price_text"] for view in investments.get(account_id)["holdings"] if view["identifier"] is None] == [None]
    # The printed text is replaced, not kept, when a later reading prints a whole-cent price.
    publish(books, 1, [{**bond, "price_minor": 2346, "price_text": None}, etf, holding("Cash & Sweep", None, 142394, instrument_class="cash")])
    assert {view["identifier"]: view["price_text"] for view in investments.get(account_id)["holdings"]}["SYBX"] is None
    with store.connection() as db:
        fx.c_money(db)


def test_unit_c_holdings_checks_every_stored_number_including_cost_basis_and_the_printed_price_text(books):
    """The carried finding: the contract's `c_holdings` helper compares the cost basis and the stored printed price text too, with EXP_BROK's tuples."""
    store, _, _ = books
    brok = [holding(name, identifier, value, instrument_class=kind, quantity=quantity, price_minor=price, price_text=text, cost_basis_minor=cost)
            for name, kind, identifier, value, quantity, price, text, cost in fx.EXP_BROK["holdings"]]
    account_id = publish(books, 0, brok)["account_id"]
    with store.connection() as db:
        fx.c_holdings(db, account_id, fx.EXP_BROK["holdings"])
        fx.c_money(db)
        wrong = [(*row[:6], "23.45", *row[7:]) if row[2] == "SYBX" else row for row in fx.EXP_BROK["holdings"]]
        with pytest.raises(AssertionError):
            fx.c_holdings(db, account_id, wrong)  # A different printed price text is caught.
        with pytest.raises(AssertionError):
            fx.c_holdings(db, account_id, [(*row[:7], 1) if row[2] == "SYMX" else row for row in fx.EXP_BROK["holdings"]])  # So is a different cost basis.


# === SL-05: the journeys (SC-183), through the real services ==================================================================
#
# Each test captures IN-BROK (and IN-BROK-SOLD) as PDFs, reads them with the real reader and extracts them with the contract's doubles (`local_model` by schema), the
# previous version being the version patched to v59 with the engine fault double (the new code can't reproduce v59's reading). The correction is made through
# `Investments.correct_holding` and the decision through `Investments.review`, the calls the two API routes make. Expected values are `investment_engine_fixtures`' literals
# and the contract's hand-worked numbers; every stored fact is read from SQL.

from home_manager.documents import extraction  # noqa: E402
from home_manager.finance.provenance import provenance_for  # noqa: E402
from test_investment_engine_record import PREVIOUS, expect, fault, fixture, no_network, started  # noqa: E402, F401  (no_network is autouse: C-net)
from test_pdf import pdf_store  # noqa: E402, F401

GROWTH = "SYNTH GROWTH CO"
GROWTH_NO_TICKER = (GROWTH, None, "stock", None, None, ("25", "120.10", "3,002.50", "2,500.00"), GROWTH)  # The v59 stub: no identifier for SYGC.
SEED_STUB = [fx.STUB_BROK[0], fx.STUB_BROK[1], GROWTH_NO_TICKER, fx.STUB_BROK[3]]
SOLD_STUB = [fx.STUB_BROK[0], fx.STUB_BROK[1], ("Cash & Sweep", None, "cash", None, None, (None, None, "4,426.44", None), "Cash & Sweep")]  # IN-BROK-SOLD: no SYGC.
SUM_ISSUE = ("14,997.50", "18,000.00")  # Today's sum issue when SYGC is left out: 10,000.00 + 3,573.56 + 1,423.94.
SOLD_CASH = ("Cash & Sweep", "cash", None, 442644, None, None, None, None)
GROWTH_CORRECTED = (GROWTH, "stock", "SYGC", 300000, "25", 12010, None, 250000)  # EXP_BROK's SYGC with the corrected value (the printed one is 300250).
EXP_CORRECTED = {**fx.EXP_BROK, "holdings": [*fx.EXP_BROK["holdings"][:2], GROWTH_CORRECTED, fx.EXP_BROK["holdings"][3]]}


def seeded(pdf_store, local_model, monkeypatch, engine=False):
    """IN-BROK recorded with SYGC given no identifier (v59 and the fault double; `engine=True` reads it through the engine instead), SYGC's 2026-10-31 value corrected to
    3,000.00. Returns (run, account id, SYGC's holding id H)."""
    run = fixture(pdf_store, local_model, "IN-BROK")
    with monkeypatch.context() as patch:
        if not engine:
            patch.setattr(extraction, "EXTRACTION_VERSION", PREVIOUS)
            fault(patch)
        run.stub(fx.STUB_BROK if engine else SEED_STUB, ending="18,000.00")
        run.extract()
    account_id = run.account_id
    with run.store.connection() as db:
        keys = {row[0] for row in db.execute("SELECT holding_key FROM holdings WHERE account_id=?", (account_id,))}
        h = db.execute("SELECT id FROM holdings WHERE account_id=? AND name=?", (account_id, GROWTH)).fetchone()[0]
    assert keys == ({"id:SYMX", "id:SYBX", "id:SYGC", key_of("Cash & Sweep")} if engine else {"id:SYMX", "id:SYBX", key_of(GROWTH), key_of("Cash & Sweep")})
    Investments(run.store).correct_holding(h, "value", "3000.00", as_of=DATE)
    return run, account_id, h


def sygc(run, h):
    """(key, identifier, 2026-10-31 statement value or None) of the holding, from SQL."""
    with run.store.connection() as db:
        key, identifier = db.execute("SELECT holding_key, identifier FROM holdings WHERE id=?", (h,)).fetchone()
    return key, identifier, value_of(run.store, h)


def account_issues(run):
    return Investments(run.store).valuation(run.run["publication"]["id"])["issues"]


def stored_correction(run, h):
    return rows(run.store, "SELECT id,record_type,record_id,field,value FROM record_corrections WHERE record_type='holding' AND record_id=? ORDER BY id", h)


def test_sc183_journey_a_the_same_holding_under_its_new_key_keeps_its_id_correction_and_history(pdf_store, local_model, monkeypatch):
    run, account_id, h = seeded(pdf_store, local_model, monkeypatch)
    # Step 1: the value row and exactly one correction row.
    assert sygc(run, h) == (key_of(GROWTH), None, 300000)
    saved = stored_correction(run, h)
    assert [row[1:] for row in saved] == [("holding", h, f"value {DATE}", "3000.00")]
    assert fx.EXP_BROK["holdings"][2][3] == 300250  # The printed value: the correction wins over it (today's rule).
    seed_run = run.run["id"]
    # Step 2: the new version with the engine reads STUB-BROK (SYGC's identifier printed).
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    assert run.run["id"] != seed_run and run.run["prompt_version"] == extraction.EXTRACTION_VERSION
    assert [holding["value_minor"] for holding in run.normalized["holdings"]][2] == 300250  # The reading says 3,002.50 ...
    expect(run, EXP_CORRECTED)  # ... the stored value is 300000: the account has the four holdings, C-issues([]), C2's 18,000.00 holds on the copied values.
    assert sygc(run, h) == ("id:SYGC", "SYGC", 300000)
    with run.store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM holdings WHERE account_id=?", (account_id,)).fetchone()[0] == 4
        assert db.execute("SELECT COUNT(*) FROM investment_accounts").fetchone()[0] == 1
    # Step 3: the correction row is unchanged and the provenance shows the override once.
    assert stored_correction(run, h) == saved
    with run.store.connection() as db:
        found = provenance_for(db, "holding", h)["provenance"]
    assert found["kind"] == "override" and found["override"]["count"] == 1 and found["override"]["value"] == "3000.00"
    # Step 4: Extract again on the unchanged reading (forced, so it really reads again): the same ids, key and value (FR-197).
    keys = rows(run.store, "SELECT id,holding_key,identifier,name FROM holdings ORDER BY id")
    values = rows(run.store, "SELECT id,holding_id,value_minor,created_at FROM investment_valuations WHERE holding_id IS NOT NULL ORDER BY id")
    second = run.run["id"]
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract(force=True)
    assert run.run["id"] != second
    expect(run, EXP_CORRECTED)
    assert sygc(run, h) == ("id:SYGC", "SYGC", 300000)
    assert rows(run.store, "SELECT id,holding_key,identifier,name FROM holdings ORDER BY id") == keys
    assert rows(run.store, "SELECT id,holding_id,value_minor,created_at FROM investment_valuations WHERE holding_id IS NOT NULL ORDER BY id") == values
    assert stored_correction(run, h) == saved
    assert_ledger_healthy(run.store)


def sold(pdf_store, local_model):
    """IN-BROK-SOLD captured and read in the same library: a different file (hash) for the same account and date."""
    return started(pdf_store, local_model, fx.FIXTURES["IN-BROK-SOLD"](), name="sold.pdf")


def test_sc183_journey_b_a_reissued_statement_without_the_holding_holds_the_correction_and_a_later_reading_applies_it_again(pdf_store, local_model, monkeypatch):
    run, account_id, h = seeded(pdf_store, local_model, monkeypatch)
    saved = stored_correction(run, h)
    reissued = sold(pdf_store, local_model)
    # Step 1: Extract IN-BROK-SOLD (STUB-BROK without SYGC).
    reissued.stub(SOLD_STUB, ending="18,000.00")
    reissued.extract()
    assert reissued.account_id == account_id
    expect(reissued, {"tail": fx.EXP_BROK["tail"], "value": 1800000, "checks": reissued.normalized["cross_checks"],
                      "holdings": [*fx.EXP_BROK["holdings"][:2], SOLD_CASH]}, issues=[HELD.format(name=GROWTH)])
    assert sygc(reissued, h)[2] is None  # No 2026-10-31 value row for H, and no holding's value is 300000.
    assert rows(reissued.store, "SELECT COUNT(*) FROM investment_valuations WHERE holding_id=? AND as_of=?", h, DATE) == [(0,)]
    assert 300000 not in [row[0] for row in rows(reissued.store, "SELECT value_minor FROM investment_valuations WHERE holding_id IS NOT NULL AND as_of=?", DATE)]
    fx.c_issues(account_issues(reissued), [HELD.format(name=GROWTH)])
    # Step 2: the correction row is unchanged and still the latest of its field; the holding stays (its history).
    assert stored_correction(reissued, h) == saved
    assert rows(reissued.store, "SELECT id FROM holdings WHERE id=?", h) == [(h,)]
    assert sygc(reissued, h)[0] == key_of(GROWTH)
    # Step 3: Extract again on IN-BROK (the original file, forced): SYGC is listed again, so H takes its correction back and the issue goes.
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract(force=True)
    expect(run, EXP_CORRECTED)
    assert sygc(run, h) == ("id:SYGC", "SYGC", 300000)
    assert account_issues(run) == []
    assert stored_correction(run, h) == saved
    assert_ledger_healthy(run.store)


def test_sc183_journey_b_step4_a_re_read_after_an_engine_failure_that_omits_the_holding_holds_the_correction_and_writes_nothing_onto_another(pdf_store, local_model, monkeypatch):
    run, account_id, h = seeded(pdf_store, local_model, monkeypatch)
    saved = stored_correction(run, h)
    with monkeypatch.context() as patch:
        fault(patch)
        run.stub(SOLD_STUB[:2] + [fx.STUB_BROK[3]], ending="18,000.00")  # The model's reading: SYMX, SYBX, Cash & Sweep 1,423.94 (no SYGC).
        run.extract()
    assert run.run["prompt_version"] == extraction.EXTRACTION_VERSION
    fx.c_issues(account_issues(run), [SUM_ISSUE, HELD.format(name=GROWTH)])  # Today's sum issue, then the held one (the reading's issues come first).
    assert sygc(run, h)[2] is None
    assert 300000 not in [row[0] for row in rows(run.store, "SELECT value_minor FROM investment_valuations WHERE holding_id IS NOT NULL AND as_of=?", DATE)]
    assert stored_correction(run, h) == saved
    with run.store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM holdings WHERE account_id=?", (account_id,)).fetchone()[0] == 4  # H stays; no new holding.
    assert_ledger_healthy(run.store)


def test_sc183_variant_reverse_move_a_holding_that_lost_its_ticker_keeps_its_id_and_correction_under_the_name_key(pdf_store, local_model, monkeypatch):
    run, account_id, h = seeded(pdf_store, local_model, monkeypatch, engine=True)  # Read through the engine: key id:SYGC.
    saved = stored_correction(run, h)
    assert sygc(run, h) == ("id:SYGC", "SYGC", 300000)
    with monkeypatch.context() as patch:
        fault(patch)
        run.stub(SEED_STUB, ending="18,000.00")  # The model gives SYGC no identifier.
        run.extract(force=True)
    assert sygc(run, h)[0] == key_of(GROWTH) and sygc(run, h)[2] == 300000
    with run.store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM holdings WHERE account_id=?", (account_id,)).fetchone()[0] == 4
    assert stored_correction(run, h) == saved
    fx.c_issues(account_issues(run), [])
    assert_ledger_healthy(run.store)


def test_sc183_variant_a_decided_statement_is_never_rewritten(pdf_store, local_model, monkeypatch):
    run, account_id, h = seeded(pdf_store, local_model, monkeypatch)
    Investments(run.store).review(run.run["publication"]["id"], "verified")
    tables = ("holdings", "investment_valuations", "record_corrections")
    before = {name: rows(run.store, f"SELECT * FROM {name} ORDER BY id") for name in tables}
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    assert run.run["publication"]["status"] == "kept_reviewed"
    assert {name: rows(run.store, f"SELECT * FROM {name} ORDER BY id") for name in tables} == before
    assert sygc(run, h) == (key_of(GROWTH), None, 300000)  # Not moved: the statement was decided.
    assert_ledger_healthy(run.store)


def test_sc183_variant_a_correction_on_a_listed_holding_wins_over_the_printed_value(pdf_store, local_model, monkeypatch):
    run, account_id, h = seeded(pdf_store, local_model, monkeypatch, engine=True)
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract(force=True)
    assert run.normalized["holdings"][2]["value_minor"] == 300250  # Printed 3,002.50.
    assert sygc(run, h) == ("id:SYGC", "SYGC", 300000)  # Stored: the correction, not the printed value.
    assert_ledger_healthy(run.store)


# --- The open question, pinned as it is today ---------------------------------------------------------------------------------

HELD_TEXT = ("Your change to SYNTH GROWTH CO (value on 2026-10-31) wasn't applied: this reading doesn't list that holding. "
             "Check the holdings and make the change again.")


def test_open_question_a_holding_listed_without_a_value_is_held_with_the_issue_and_applies_again_when_a_later_reading_prints_a_value(books):
    """FR-194 (b), the invariant "a correction a new reading can't place is held, never lost" (spec Goals): a holding the reading lists but gives no value for loses its
    value row, so its value correction has nothing to apply to; it is held with the same issue, kept in the history, and applies again when a later reading prints a value."""
    store, investments, _ = books
    brok = [holding("SYNTH GROWTH CO", "SYGC", 300250), holding("Cash & Sweep", None, 142394, instrument_class="cash")]
    account_id = publish(books, 0, brok)["account_id"]
    growth = id_of(store, account_id, "id:SYGC")
    correct(investments, growth, "3000.00")
    saved = corrections(store, growth)
    assert len(saved) == 1 and value_of(store, growth) == 300000
    result = publish(books, 1, [holding("SYNTH GROWTH CO", "SYGC", None), brok[1]])
    assert value_of(store, growth) is None and result["held"] == [HELD_TEXT] and issues_of(store, account_id) == [HELD_TEXT]
    assert corrections(store, growth) == saved and id_of(store, account_id, "id:SYGC") == growth  # Kept in the history; the holding is the same one.
    assert rows(store, "SELECT count(*) FROM holdings WHERE account_id=?", account_id) == [(2,)]
    # A later reading prints a value again: the correction applies, and the issue goes.
    result = publish(books, 2, [holding("SYNTH GROWTH CO", "SYGC", 300250), brok[1]])
    assert value_of(store, growth) == 300000 and result["held"] == [] and issues_of(store, account_id) == []
    assert corrections(store, growth) == saved
