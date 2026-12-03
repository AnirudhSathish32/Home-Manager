"""Record for investment statements (specs/pdf-table-engine-investments/test-contract.md), slice SL-03: SC-176 (b) SCAN-BROK and the reading-level unit test of (c), and
SC-185 step 3 (the migration). Later slices add the engine's own scenarios (SL-04, SL-06, SL-07).

SC-176 (b) goes through the real services: `make_pdf` of one image-only page into the Inbox, the vision stub transcribing `SCAN_LINES`, then `ExtractionService` with
the contract's doubles (`local_model`, answers in the order the questions are asked). Expected values are `investment_engine_fixtures`'s literals, never what the code
produced. No model or network call beyond the local stubs: `no_network` is autouse.
"""

from pathlib import Path
import re
import sqlite3

from conftest import assert_ledger_healthy, inbox_scan
from home_manager.core.jobs import Work
from home_manager.core.money import MoneyError, to_minor
from home_manager.documents import extraction
from home_manager.documents.extraction import ExtractionService, InvestmentLine, investment_rows
from home_manager.documents.layout_context import evidence_lines
from home_manager.documents.pdf_reader import read_result
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.documents.receipt_service import ReceiptService
from home_manager.finance.investments import Investments
from home_manager.library import storage
import investment_engine_fixtures as fx
from model_server import vision_answer
from test_paystub_engine_record import no_network  # noqa: F401  (autouse: C-net)
from test_pdf import make_pdf, pdf_store  # noqa: F401


def cite(lines, text, quote=None):
    """Evidence citing the transcribed line that starts with `text`."""
    line = next(line for line in lines if line.text.startswith(text))
    return [{"line_id": line.id, "quote": quote or line.text}]


def scanned(pdf_store, local_model, transcription):
    """A one-page scanned PDF whose vision stub transcribes `transcription`: no text page, so no engine runs. Returns (store, service, parse id, doc, evidence lines)."""
    inbox, store = pdf_store
    make_pdf(inbox / "scan.pdf", [None])
    inbox_scan(store)
    doc = next(item for item in store.documents()["items"] if item["relative_path"].endswith("scan.pdf"))
    local_model["output"] = vision_answer("\n".join(transcription))
    service = ReceiptService(store)
    parse_id, _ = service.enqueue(doc["id"], vision=local_model["config"])
    service.run(parse_id, Work.detached())
    parsed = service.get(parse_id)
    assert parsed["status"] == "succeeded", parsed["error"]
    assert [page["method"] for page in parsed["result"]["pages"]] == ["vision_model"]
    return store, service, parse_id, doc, evidence_lines(read_result(parsed["result"]))


def model_answers(lines):
    """STUB-BROK (the right one) as the model's three answers: the classification, the summary and the holding rows, each citing the printed line it copies from."""
    summary = fx.STUB_SUMMARY
    field = lambda text, label, quote=None: {"value": text, "status": "proposed", "evidence": cite(lines, label, quote or text)}  # noqa: E731
    answers = {"institution": field(summary["institution"], "SYNTH BROKERAGE"), "account_name": field(summary["account_name"], "SYNTH BROKERAGE", "SYNTH BROKERAGE"),
               "account_reference": field(summary["reference"], "Account Number", "1111"), "period_end": field(summary["period_end"], "Statement Period", "10/31/2026"),
               "ending_value": field(summary["ending"], summary["cites"]), "currency": field(summary["currency"], "SYNTH BROKERAGE", "SYNTH BROKERAGE")}
    empty = {"activity_type": None, "contribution_source": None, "date": None, "rate": None, "maturity_date": None}
    entries = [{"row_type": "holding", "description": description, "identifier": identifier, "instrument_class": kind, **empty, "quantity": quantity, "price": price,
                "amount": amount, "cost_basis": cost, "evidence": cite(lines, line)} for description, identifier, kind, _, _, (quantity, price, amount, cost), line in fx.STUB_BROK]
    classified = {"document_type": "investment_statement", "evidence": cite(lines, "SYNTH BROKERAGE"), "issuer": answers["institution"],
                  "document_date": answers["period_end"]}
    return [classified, answers, {"entries": entries}]


def test_sc176_b_scan_brok_keeps_the_models_numbers_with_the_printed_price_and_no_precision_issue(pdf_store, local_model):
    store, service, parse_id, doc, lines = scanned(pdf_store, local_model, fx.SCAN_LINES)
    local_model["outputs"] = model_answers(lines)
    extractions = ExtractionService(store, service)
    run_id, _ = extractions.enqueue(doc["id"], parse_id, ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning"))
    extractions.run(run_id, Work.detached())
    run = extractions.get(run_id)
    assert run["status"] == "succeeded", run["error"]
    normalized = run["result"]["normalized"]
    # The holdings are EXP_BROK's, each number printed in its cited line; SYBX's price is 2346 with the printed text.
    assert [(h["name"], h["instrument_class"], h["identifier"], h["value_minor"], h["quantity"], h["price_minor"], h["price_text"], h["cost_basis_minor"])
            for h in normalized["holdings"]] == [(name, kind, identifier, value, quantity, price, text, cost) for name, kind, identifier, value, quantity, price, text, cost
                                                 in fx.EXP_BROK["holdings"]]
    assert not [issue for issue in normalized["issues"] if "Amount has more precision than USD allows" in issue]
    fx.c_issues(normalized["issues"], [])  # C-issues([])
    fx.c_checks(normalized, 1)  # Today's sum check only: C1 is not run on a scan.
    with store.connection() as db:
        account_id = fx.c_account(db, fx.EXP_BROK["tail"], fx.EXP_BROK["value"])
        fx.c_holdings(db, account_id, fx.EXP_BROK["holdings"])  # Stored: the rounded price and the printed text, and the cost basis.
        fx.c_money(db)
    assert {view["identifier"]: view["price_text"] for view in Investments(store).get(account_id)["holdings"] if view["identifier"]} == {"SYMX": None, "SYBX": "23.4567",
                                                                                                                                    "SYGC": None}
    # C-no-anchor-rows: no table was read from a text layer, so no native anchoring ran or spoke (FR-190, OD-1).
    assert not [note for note in [*normalized["issues"], *normalized.get("notes", [])] if "no unambiguous native source column" in note or "cites several native table rows" in note]
    assert_ledger_healthy(store)


def test_sc176_c_unit_a_holding_price_is_judged_by_its_value_and_keeps_its_printed_text_only_when_it_has_more_decimals_than_cents():
    """The reading-level unit test: `10.1200` is 1,012 whole cents (no text), `23.4567` is 2,346 half up with its text, `99.875` is 9,988 with its text."""
    def rows_of(*prices, currency="USD"):
        entries = [InvestmentLine.model_validate({
            "row_type": "holding", "description": f"Holding {number}", "identifier": None, "instrument_class": "stock", "activity_type": None, "contribution_source": None,
            "date": None, "quantity": None, "price": price, "amount": "100.00", "cost_basis": None, "rate": None, "maturity_date": None,
            "evidence": [{"line_id": "line-1", "quote": f"Holding {number} {price}"}]}) for number, price in enumerate(prices, 1)]
        issues, record = [], {"value_minor": None, "cross_checks": 0}

        def money(text, what, magnitude=False):  # normalize's own: a text that isn't an amount is an issue and no value.
            try:
                return None if text is None else abs(to_minor(text, currency)) if magnitude else to_minor(text, currency)
            except MoneyError as exc:
                issues.append(f"{what}: {exc}")
                return None
        investment_rows(record, entries, money, issues, currency, lambda values: None if None in values else sum(values))
        return [(h["price_minor"], h["price_text"]) for h in record["holdings"]], issues

    prices, issues = rows_of("10.1200", "23.4567", "99.875", "250.00", "$120.10", "-26.4567", "0.005", "7")
    assert prices == [(1012, None), (2346, "23.4567"), (9988, "99.875"), (25000, None), (12010, None), (2646, "26.4567"), (1, "0.005"), (700, None)]
    assert issues == []  # Never a "more precision" issue for a price.
    # No price printed: none stored. A text that is no number keeps today's money path and its issue; a currency with no minor-unit rule does too.
    assert rows_of(None)[0] == [(None, None)]
    prices, issues = rows_of("n/a")
    assert prices == [(None, None)] and len(issues) == 1 and issues[0].startswith("Holding 1 price")
    assert rows_of("1.5", currency="JPY")[0] == [(2, "1.5")]  # JPY has no minor unit: half up to the yen.


# === SC-185 step 3: the migration =============================================================================================

def test_sc185_step3_the_one_new_migration_only_adds_one_nullable_column_and_every_existing_row_keeps_it_null():
    folder = Path(extraction.__file__).resolve().parent.parent / "library" / "migrations"
    names = sorted(path.name for path in folder.iterdir() if path.suffix == ".sql")
    assert names[84:] == ["085_investment_printed_price.sql"]  # At most one new file, and it is this one (SC-184's listing tests accept exactly it).
    script = (folder / names[84]).read_text()
    code = [line.strip() for line in script.splitlines() if line.strip() and not line.strip().startswith("--")]
    assert [line for line in code if not re.fullmatch(r"ALTER TABLE investment_valuations ADD COLUMN price_text TEXT;|PRAGMA user_version=85;", line)] == []
    assert not re.search(r"\b(UPDATE|INSERT|DELETE|DROP)\b", "\n".join(code), re.IGNORECASE)
    # A library holding a reading of IN-BROK (EXP_BROK's rows, as the previous version stored them: no printed price) migrates with every row as it was.
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        for number, path in storage.MIGRATIONS:
            if number < 85:
                db.executescript(path.read_text())
        db.execute("INSERT INTO investment_accounts(kind,name,institution,currency,account_key,source,created_at,updated_at) "
                   "VALUES('brokerage','SYNTH BROKERAGE Brokerage 1111','SYNTH BROKERAGE','USD','synth brokerage|1111|USD','statement','t','t')")
        db.execute("INSERT INTO investment_valuations(account_id,holding_id,as_of,value_minor,source,review_status,created_at,updated_at) "
                   "VALUES(1,NULL,'2026-10-31',?,'statement','proposed','t','t')", (fx.EXP_BROK["value"],))
        for number, (name, kind, identifier, value, quantity, price, _, cost) in enumerate(fx.EXP_BROK["holdings"], 1):
            db.execute("INSERT INTO holdings(account_id,instrument_class,name,identifier,holding_key,created_at,updated_at) VALUES(1,?,?,?,?,'t','t')",
                       (kind, name, identifier, f"k{number}"))
            db.execute("INSERT INTO investment_valuations(account_id,holding_id,as_of,value_minor,quantity,price_minor,cost_basis_minor,source,review_status,created_at,updated_at) "
                       "VALUES(1,?,'2026-10-31',?,?,?,?,'statement','proposed','t','t')", (number, value, quantity, price, cost))
        db.commit()
        before = [dict(row) for row in db.execute("SELECT * FROM investment_valuations ORDER BY id")]
        assert len(before) == 5
        storage.apply_migrations(db, 84)
        after = [dict(row) for row in db.execute("SELECT * FROM investment_valuations ORDER BY id")]
        assert [row.pop("price_text") for row in after] == [None] * 5
        assert after == before
    finally:
        db.close()
