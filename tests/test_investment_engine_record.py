"""Record for investment statements (specs/pdf-table-engine-investments/test-contract.md), slice SL-03: SC-176 (b) SCAN-BROK and the reading-level unit test of (c), and
SC-185 step 3 (the migration). SL-04 adds Record on one account below (SC-170 – SC-180, SC-185, SC-186 for one account); later slices add SL-06, SL-07.

SL-07 adds SC-181 (evidence lights the printed words) and the server side of SC-176 step 5 (the printed price and the page's holdings and notes), below.

SC-176 (b) goes through the real services: `make_pdf` of one image-only page into the Inbox, the vision stub transcribing `SCAN_LINES`, then `ExtractionService` with
the contract's doubles (`local_model`, answers in the order the questions are asked). Expected values are `investment_engine_fixtures`'s literals, never what the code
produced. No model or network call beyond the local stubs: `no_network` is autouse.
"""

import hashlib
import json
import logging
from pathlib import Path
import random
import re
import sqlite3

import pytest

from conftest import assert_ledger_healthy, inbox_scan
from conftest import inbox_scan as scan_inbox
from home_manager.core.jobs import Work
from home_manager.core.money import MoneyError, to_minor
from home_manager.documents import extraction, native_values
from home_manager.documents.extraction import ExtractionService, InvestmentLine, investment_rows
from home_manager.documents.layout_context import evidence_lines
from home_manager.documents.pdf_reader import read_result
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.documents.receipt_service import ReceiptService
from home_manager.finance import investment_tables
from home_manager.finance.investments import Investments
from home_manager.finance.provenance import provenance_for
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


# === SL-04: Record on one account ================================================================================================
#
# SC-170 – SC-180, SC-185 (1, 2), SC-186 for IN-BROK-STRAY, IN-TWIN and IN-BROK-CASH, and the duplicate-capture variant, each through the real services with the
# contract's doubles (`local_model` by schema). Every expected value is a literal of `investment_engine_fixtures`, written by hand from the contract.

NOT_GRID = "-layout-table-"
FAILED = "The holdings couldn't be read from the printed columns, so the reading's amounts were used; check them."
NO_TABLE = "Page 1: no holdings table was found in the printed columns, so its amounts are the reading's; check them."
PREVIOUS = "typed-extraction-v59-receipt-engine"
FEATURE_WORDS = ("column", "guess", "table", "unplaced", "unclassified", "section total", "native source column", "several native table rows", "printed columns")


class Inv:
    """One fixture captured, read and then extracted through the real services; the reasoning model answers by schema."""

    def __init__(self, store, service, local_model, parse_id, doc):
        self.store, self.service, self.local_model, self.parse_id, self.doc = store, service, local_model, parse_id, doc
        self.evidence = read_result(service.get(parse_id)["result"])
        self.lines = evidence_lines(self.evidence)
        self.extraction = ExtractionService(store, service)
        self.run = None
        self.before = len(local_model["requests"])

    def cite(self, text, quote=None):
        line = next((line for line in self.lines if line.text.startswith(text)), None) or next(line for line in self.lines if text in line.text)
        return [{"line_id": line.id, "quote": quote or line.text}]

    def field(self, text, label, quote=None):
        return {"value": text, "status": "proposed", "evidence": self.cite(label, quote or text)}

    def entry(self, description, identifier, kind, rate, maturity, numbers, cites, row_type="holding", **more):
        quantity, price, amount, cost = numbers
        empty = {"activity_type": None, "contribution_source": None, "date": None}
        evidence = [item for label in ([cites] if isinstance(cites, str) else cites) for item in self.cite(label)]
        return {"row_type": row_type, "description": description, "identifier": identifier, "instrument_class": kind, **empty, "quantity": quantity, "price": price,
                "amount": amount, "cost_basis": cost, "rate": rate, "maturity_date": maturity, "evidence": evidence, **more}

    def stub(self, holdings=fx.STUB_BROK_WRONG, summary=None, ending=fx.STUB_BROK_WRONG_ENDING, extra=(), cites=None):
        """The contract's doubles: the classification, the summary (`ending` as the model reads it, citing `cites`) and the one rows answer."""
        summary = summary or fx.STUB_SUMMARY
        found = {"institution": self.field(summary["institution"], summary["institution"]), "account_name": self.field(summary["account_name"], summary["institution"],
                                                                                                                       summary["institution"]),
                 "account_reference": self.field(summary["reference"], "Account", summary["reference"]), "period_end": self.field("2026-10-31", "Statement Period", "10/31/2026"),
                 "ending_value": {"value": ending, "status": "proposed", "evidence": self.cite(cites or summary["cites"])}, "currency": self.field("USD", summary["institution"], summary["institution"])}
        entries = [self.entry(*row[:6], row[6]) for row in holdings] + list(extra)
        classified = {"document_type": "investment_statement", "evidence": self.cite(summary["institution"]), "issuer": found["institution"], "document_date": found["period_end"]}
        self.local_model["by_schema"] = {"Classification": [classified], "InvestmentStatementSummary": [found], "InvestmentLines": [{"entries": entries}]}
        self.before = len(self.local_model["requests"])

    def extract(self, force=False, config=None, home=None):
        config = config or ReasoningConfig(base_url=self.local_model["config"].base_url, model="synthetic-reasoning")
        run_id, _ = self.extraction.enqueue(self.doc["id"], self.parse_id, config, force=force, home_currency=home)
        self.extraction.run(run_id, Work.detached())
        self.run = self.extraction.get(run_id)
        assert self.run["status"] == "succeeded", self.run["error"]
        return self.run

    def asked(self):
        return [request["response_format"]["json_schema"]["name"] for request in self.local_model["requests"][self.before:]]

    def requests(self, schema):
        return [json.loads(request["messages"][1]["content"]) for request in self.local_model["requests"][self.before:]
                if request["response_format"]["json_schema"]["name"] == schema]

    @property
    def normalized(self):
        return self.run["result"]["normalized"]

    @property
    def notes(self):
        return self.normalized.get("notes", [])

    @property
    def guesses(self):
        return (self.normalized.get("details") or {}).get("guesses", [])

    @property
    def account_id(self):
        return self.run["publication"]["account_id"]

    def fingerprint(self):
        """C-docs: the preserved original and every file of the reading folder, by sha256."""
        folder = self.service.folder(self.parse_id)
        files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(folder.iterdir()) if path.is_file()}
        blob = self.store.blob_path(self.service.get(self.parse_id)["blob_hash"])
        return hashlib.sha256(blob.read_bytes()).hexdigest(), files


def started(pdf_store, local_model, pages, name="statement.pdf", shuffle=None):
    """The fixture captured and read by the real reader: no model call, every page embedded text (P-check)."""
    inbox, store = pdf_store
    if shuffle is not None:
        pages = [{"items": random.Random(shuffle).sample(page["items"], len(page["items"]))} if isinstance(page, dict) else page for page in pages]
    make_pdf(inbox / name, pages)
    scan_inbox(store)
    doc = next(item for item in store.documents()["items"] if item["relative_path"].endswith(name))
    service = ReceiptService(store)
    asked = len(local_model["requests"])
    parse_id, _ = service.enqueue(doc["id"], vision=local_model["config"])
    service.run(parse_id, Work.detached())
    parsed = service.get(parse_id)
    assert parsed["status"] == "succeeded", parsed["error"]
    assert len(local_model["requests"]) == asked
    assert [page["method"] for page in parsed["result"]["pages"]] == ["embedded_text"] * len(pages)
    return Inv(store, service, local_model, parse_id, doc)


def fixture(pdf_store, local_model, name, **options):
    return started(pdf_store, local_model, fx.FIXTURES[name](), **options)


def expect(run, exp, issues=(), checks=None):
    """C-account, C-holdings, C-issues, C-checks and C-money for one statement."""
    with run.store.connection() as db:
        account_id = fx.c_account(db, exp["tail"], exp["value"])
        fx.c_holdings(db, account_id, exp["holdings"])
        fx.c_money(db)
    fx.c_issues(Investments(run.store).valuation(run.run["publication"]["id"])["issues"], list(issues))
    fx.c_checks(run.normalized, exp["checks"] if checks is None else checks)
    return account_id


def no_grid(run):
    """C-no-grid: every table a request after the classification carried is the holding engine's, never the reader's printed grid."""
    for request in [*run.requests("InvestmentStatementSummary"), *run.requests("InvestmentLines")]:
        assert all(NOT_GRID not in table["table_id"] for table in request.get("reported_tables", [])), request["reported_tables"]


def no_feature_issue(run):
    """C-no-feature-issue and C-no-anchoring: no issue names a column, a guess, a table, an unplaced line, a section total or the native anchoring."""
    issues = [issue.lower() for issue in run.normalized["issues"]]
    assert not [issue for issue in issues if any(word in issue for word in FEATURE_WORDS)], issues
    assert not [note for note in [*run.normalized["issues"], *run.notes] if "no unambiguous native source column" in note or "cites several native table rows" in note
                or "native table row(s)" in note]


def planned_questions(run):
    """C-model-calls: the classification once, the summary once and one holdings question; the engine adds none."""
    assert run.asked() == ["Classification", "InvestmentStatementSummary", "InvestmentLines"]


@pytest.fixture
def anchoring(monkeypatch):
    """C-no-anchor-rows: neither native anchoring function is called for an investment statement."""
    calls = []
    for name in ("anchor_rows", "anchor_summary"):
        original = getattr(native_values, name)

        def spy(*args, _original=original, _name=name, **kwargs):
            calls.append(_name)
            return _original(*args, **kwargs)
        monkeypatch.setattr(native_values, name, spy)
    return calls


def fault(monkeypatch):
    def raises(*args, **kwargs):
        raise RuntimeError("injected engine fault")
    monkeypatch.setattr(investment_tables, "read", raises)


# --- Doubles for the variants ------------------------------------------------------------------------------------------------------------------------------

def with_cost(exp, cost=None):
    """EXP rows with every cost basis replaced (SC-170 (d))."""
    return {**exp, "holdings": [(*row[:7], cost) for row in exp["holdings"]]}


# === SC-170: every holding number from its printed cell =========================================================================

def test_sc170_every_holding_number_is_its_printed_cell_although_the_model_was_wrong_everywhere(pdf_store, local_model, anchoring):
    run = fixture(pdf_store, local_model, "IN-BROK")
    before = run.fingerprint()
    run.stub()  # STUB-BROK-WRONG, its ending value 18,500.00 too.
    run.extract()
    expect(run, fx.EXP_BROK)  # EXP-BROK: C-account, C-holdings (with the printed price and cost basis), C-issues([]), C-checks(5), C-money.
    assert run.guesses == [] and not [note for note in run.notes if note.startswith("Page ")]
    no_grid(run)
    no_feature_issue(run)
    assert anchoring == []  # C-no-anchor-rows
    planned_questions(run)  # C-model-calls: three requests.
    assert run.fingerprint() == before  # C-docs
    assert Investments(run.store).pending() and run.run["publication"]["review_status"] == "proposed"  # Waits in Review.
    # Step 4: the holdings request carries the engine's holding table as cells with their roles, and no grid.
    tables = [table for request in run.requests("InvestmentLines") for table in request["reported_tables"]]
    assert len(tables) == 1 and tables[0]["source"] == "pdf_text" and "-holdings-" in tables[0]["table_id"]
    assert [tables[0]["roles"][str(number)] for number in range(1, 7)] == ["other", "quantity", "price", "value", "cost_basis", "gain"]
    assert [[cell["text"] for cell in row["cells"]] for row in tables[0]["rows"]][1][:6] == ["SYNTH BOND INDEX FUND", "SYBX", "152.347", "23.4567", "3,573.56", "3,600.00"]  # Cell 0 is the label; the symbol is a column.
    # Step 5: no holding for any anchor line.
    names = [holding["name"] for holding in run.normalized["holdings"]]
    assert not [name for name in names if any(word in name for word in ("Total", "Ending", "Beginning", "Deposits", "Withdrawals", "Fees", "Change"))]
    assert run.normalized["value_minor"] == 1800000 and run.normalized["ending_value_minor"] == 1800000
    # Each holding's locator names its row's line and the cells its numbers were copied from (P8).
    locator = run.normalized["holdings"][1]["locator"]
    assert [locator["cells"][name]["quote"] for name in ("value", "quantity", "price", "cost_basis")] == ["3,573.56", "152.347", "23.4567", "3,600.00"]
    assert run.normalized["locator"]["cells"]["ending_value"]["quote"] == "18,000.00" and run.run["result"]["summary_cell_evidence"]["ending_value"]["quote"] == "18,000.00"
    assert_ledger_healthy(run.store)


def test_sc170_b_the_models_right_numbers_give_the_same_holdings(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK)
    assert_ledger_healthy(run.store)


def test_sc170_c_a_unit_cost_column_is_never_a_holdings_value_or_price(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-UNIT")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK, checks=run.normalized["cross_checks"])
    unit_costs = {2000000, 20000, 2363, 10000}  # 200.00, 23.63 and 100.00 in cents (the contract's Unit Cost values).
    assert not [holding for holding in run.normalized["holdings"] if holding["value_minor"] in unit_costs or holding["price_minor"] in (20000, 10000)]
    assert [holding["price_minor"] for holding in run.normalized["holdings"]] == [25000, 2346, 12010, None]


def test_cr1_2_a_quantity_printed_with_its_unit_word_is_copied_and_checked_by_c1(pdf_store, local_model):
    """CR1-2 (FR-178): `40 shares` and `25 shares` are the quantities 40 and 25, so C1 (quantity x price = value) holds on them like IN-BROK's."""
    run = fixture(pdf_store, local_model, "IN-BROK-SHARES")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK)
    assert [holding["quantity"] for holding in run.normalized["holdings"]][:3] == ["40", "152.347", "25"]


def test_sc170_d_with_no_gain_column_and_no_heading_no_cost_basis_is_recorded(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-NOGAIN")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    expect(run, with_cost(fx.EXP_BROK), checks=run.normalized["cross_checks"])
    assert run.guesses == []


def test_sc170_e_a_stray_amount_is_an_unplaced_note_and_no_issue(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-STRAY")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK)
    assert [note for note in run.notes if "Page 1" in note and "Pending settlement" in note]
    no_feature_issue(run)


def test_sc170_f_a_shuffled_content_stream_gives_the_same_holdings(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK", shuffle=7)
    run.stub()
    run.extract()
    expect(run, fx.EXP_BROK)


# === SC-171: columns by alignment, headings never required ======================================================================

@pytest.mark.parametrize("name", ["IN-BROK-ODD", "IN-BROK-NOHEAD", "IN-BROK-2P-HEAD", "IN-BROK-2P-NOHEAD"])
def test_sc171_the_same_holdings_whatever_the_headings_or_pages(pdf_store, local_model, anchoring, name):
    run = fixture(pdf_store, local_model, name)
    run.stub()
    run.extract()
    expect(run, fx.EXP_BROK)  # For NOHEAD: SYBX quantity 152.347 and price 2346 with the text 23.4567 (G1).
    no_grid(run)
    assert anchoring == []
    assert run.guesses == []


def test_sc171_e_two_columns_that_add_up_guess_the_right_most_value(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-TWIN")
    summary = {"institution": "SYNTH RETIREMENT PLAN", "account_name": "Retirement Plan", "reference": "5555", "cites": "Ending Balance"}
    run.stub([("SYNTH FUND A", None, "mutual_fund", None, None, ("1.000", "1.00", "1.00", None), "SYNTH FUND A"),
              ("SYNTH FUND B", None, "mutual_fund", None, None, ("2.000", "2.00", "2.00", None), "SYNTH FUND B")], summary, ending="7,000.00")
    run.extract()
    exp = {"tail": "|5555|USD", "value": 700000, "checks": run.normalized["cross_checks"],
           "holdings": [("SYNTH FUND A", "mutual_fund", None, 500000, None, None, None, None), ("SYNTH FUND B", "mutual_fund", None, 200000, None, None, None, None)]}
    expect(run, exp)
    assert [note for note in run.notes if "Page 1" in note and "right-most" in note]
    assert [guess["kind"] for guess in run.guesses] == ["value_column"]
    no_feature_issue(run)


# === SC-172: lines under a holding, sections and their totals ===================================================================

ADMIRAL = ("ADMIRAL SHARES", None, "mutual_fund", None, None, (None, None, "3,573.56", None), "ADMIRAL SHARES")


def test_sc172_a_wrapped_name_joins_its_row_and_each_section_total_is_a_check(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-WRAP")
    run.stub([*fx.STUB_BROK[:2], ADMIRAL, *fx.STUB_BROK[2:]], ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK, checks=7)  # C1 3 + C2 1 + C3 1 + C4 2.
    sybx = next(holding for holding in run.normalized["holdings"] if holding["name"] == "SYNTH BOND INDEX FUND")
    texts = {line.id: line.text for line in run.lines}
    assert [texts[line_id] for line_id in sybx["locator"]["line_ids"]][0].startswith("SYNTH BOND INDEX FUND") and \
        [texts[line_id] for line_id in sybx["locator"]["line_ids"]][1].startswith("ADMIRAL SHARES")  # The evidence lists y 480 then y 468.
    assert not [holding for holding in run.normalized["holdings"] if holding["name"] in ("ADMIRAL SHARES", "Total Equities", "Total Mutual Funds")]
    assert [note for note in run.notes if "ADMIRAL SHARES" in note]
    no_feature_issue(run)


def test_sc172_b_a_section_total_that_is_not_its_holdings_sum_is_a_note_never_an_issue(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "WRAP-BADSEC")
    run.stub([*fx.STUB_BROK[:2], ADMIRAL, *fx.STUB_BROK[2:]], ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK, checks=6)
    assert [note for note in run.notes if "Total Mutual Funds" in note and "3,537.56" in note and "3,573.56" in note]
    no_feature_issue(run)


# === SC-173: the account summary block ==========================================================================================

@pytest.mark.parametrize("name", ["IN-BROK-SIGNS", "IN-BROK-YTDFIRST", "IN-BROK-ONECOL"])
def test_sc173_the_summary_block_is_judged_in_its_this_period_column_and_holds(pdf_store, local_model, name):
    run = fixture(pdf_store, local_model, name)
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK)  # C3 holds (the fifth check) and no issue.
    assert 1500000 not in [holding["value_minor"] for holding in run.normalized["holdings"]] and run.normalized["value_minor"] == 1800000


# === SC-174: plan statements and a table that adds up but isn't the holdings ====================================================

def test_sc174_a_the_funds_table_is_the_holdings_and_c1_holds_by_range(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-401K")
    summary = {"institution": "SYNTH RETIREMENT PLAN", "account_name": "Retirement Plan", "reference": "3333", "cites": "Ending Balance"}
    run.stub(fx.STUB_401K, summary, ending="14,494.19")
    run.extract()
    expect(run, fx.EXP_401K)  # C-checks(4): C1 2 + C2 2; no issue about 12,493.82.
    assert run.guesses == [] and 1399419 not in [holding["value_minor"] for holding in run.normalized["holdings"]]
    no_grid(run)


def test_sc174_b_the_table_with_a_quantity_times_price_column_stays_the_holdings_when_balance_by_source_prints_first(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "401K-SOURCE-FIRST")
    summary = {"institution": "SYNTH RETIREMENT PLAN", "account_name": "Retirement Plan", "reference": "3333", "cites": "Ending Balance"}
    run.stub(fx.STUB_401K, summary, ending="14,494.19")
    run.extract()
    expect(run, fx.EXP_401K, checks=run.normalized["cross_checks"])
    assert run.guesses == []


def test_sc174_c_the_table_the_models_holdings_cite_is_the_holdings_without_a_guess(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "401K-NOUNITS")
    summary = {"institution": "SYNTH RETIREMENT PLAN", "account_name": "Retirement Plan", "reference": "3333", "cites": "Ending Balance"}
    run.stub(fx.STUB_401K, summary, ending="14,494.19")
    run.extract()
    exp = {"tail": "|3333|USD", "value": 1449419, "checks": run.normalized["cross_checks"],
           "holdings": [("SYNTH 2050 TARGET FUND", "target_date", None, 1249419, None, None, None, None), ("SYNTH STABLE VALUE FUND", "other", None, 200000, None, None, None, None)]}
    expect(run, exp)
    assert run.guesses == []


def test_sc174_d_with_no_holdings_cited_the_first_table_is_taken_with_a_guess_and_each_row_is_recorded_by_its_printed_name(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "401K-NOUNITS")
    summary = {"institution": "SYNTH RETIREMENT PLAN", "account_name": "Retirement Plan", "reference": "3333", "cites": "Ending Balance"}
    run.stub([], summary, ending="14,494.19")
    run.extract()
    exp = {"tail": "|3333|USD", "value": 1449419, "checks": run.normalized["cross_checks"],
           "holdings": [("SYNTH 2050 TARGET FUND", "other", None, 1249419, None, None, None, None), ("SYNTH STABLE VALUE FUND", "other", None, 200000, None, None, None, None)]}
    expect(run, exp)
    assert sorted(guess["kind"] for guess in run.guesses) == ["holdings_table", "unclassified_row", "unclassified_row"]
    assert [note for note in run.notes if "Page 1" in note and "more than one printed table adds up to the account total" in note]
    no_feature_issue(run)


# === SC-175: matching model holdings to engine rows =============================================================================

TOTAL_AS_HOLDING = ("Total Account Value", None, "other", None, None, (None, None, "18,000.00", None), "Total Account Value")


def test_sc175_a_a_printed_row_no_holding_took_is_added_with_its_printed_name_and_a_printed_total_is_left_out(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK")
    run.stub([*fx.STUB_BROK[:2], fx.STUB_BROK[3], TOTAL_AS_HOLDING], ending="18,000.00")
    run.extract()
    exp = {**fx.EXP_BROK, "holdings": [*fx.EXP_BROK["holdings"][:2], ("SYNTH GROWTH CO", "other", "SYGC", 300250, "25", 12010, None, 250000), fx.EXP_BROK["holdings"][3]]}
    expect(run, exp)  # C-checks(5), C-issues([]).
    assert run.normalized["holdings"][2]["name"].startswith("SYNTH GROWTH CO")  # In printed order (G9).
    assert [note for note in run.notes if "SYNTH GROWTH CO" in note]
    assert [note for note in run.notes if "Total Account Value" in note and "printed total" in note]
    assert [guess["kind"] for guess in run.guesses] == ["unclassified_row"]
    no_feature_issue(run)


def test_sc175_b_two_holdings_citing_one_row_make_one_holding_and_a_note(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK")
    run.stub([fx.STUB_BROK[0], ("SYNTH TOTAL MARKET ETF (again)", "SYMX", "etf", None, None, ("40", "250.00", "10,000.00", "8,000.00"), "SYNTH TOTAL MARKET ETF"), *fx.STUB_BROK[1:]],
             ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK)
    assert len([holding for holding in run.normalized["holdings"] if holding["identifier"] == "SYMX"]) == 1
    assert [note for note in run.notes if "SYNTH TOTAL MARKET ETF" in note and "Two holdings were read" in note]


def test_sc175_c_a_holding_whose_value_is_not_printed_where_it_cites_is_left_out(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK")
    extra = [("SYNTH EXTRA FUND", None, "mutual_fund", None, None, (None, None, "250.00", None), "Statement Period")]
    run.stub([*fx.STUB_BROK, *extra], ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK)
    assert 25000 not in [holding["value_minor"] for holding in run.normalized["holdings"]]
    assert [note for note in run.notes if "SYNTH EXTRA FUND" in note]


def test_sc175_d_a_holding_whose_value_is_printed_in_the_line_it_cites_is_kept_and_the_total_no_longer_adds_up(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-STRAY")
    run.stub([*fx.STUB_BROK, ("Pending settlement", None, "other", None, None, (None, None, "250.00", None), "Pending settlement")], ending="18,000.00")
    run.extract()
    with run.store.connection() as db:
        account_id = fx.c_account(db, "|1111|USD", 1800000)
        values = {row[0]: row[1] for row in db.execute("SELECT h.name, v.value_minor FROM investment_valuations v JOIN holdings h ON h.id=v.holding_id WHERE v.account_id=?",
                                                       (account_id,))}
    assert values["Pending settlement"] == 25000
    fx.c_issues(Investments(run.store).valuation(run.run["publication"]["id"])["issues"], [("18,250.00", "18,000.00")])
    assert [note for note in run.notes if "Pending settlement" in note]
    assert not [note for note in run.notes if "wasn't placed in any column" in note]  # No unplaced note for the line the holding cites.


# === SC-176: bonds per 100 =====================================================================================================

def test_sc176_a_bonds_are_checked_per_100_and_the_printed_price_text_is_kept(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BOND")
    summary = {"institution": "SYNTH FIXED INCOME", "account_name": "Fixed Income", "reference": "4444", "cites": "Total Account Value"}
    run.stub(fx.STUB_BOND, summary, ending="15,625.00")
    run.extract()
    expect(run, fx.EXP_BOND)  # C1 holds per 100 on both rows, C2 holds on 15,500.00 and with accrued interest on 15,625.00.
    treasury = run.normalized["holdings"][0]
    assert (treasury["rate_bp"], treasury["maturity_date"]) == (425, "2030-08-15")
    assert not [issue for issue in run.normalized["issues"] if "more precision" in issue]


def test_sc176_c_401k_4dp_prints_a_price_that_is_whole_cents(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "401K-4DP")
    summary = {"institution": "SYNTH RETIREMENT PLAN", "account_name": "Retirement Plan", "reference": "3333", "cites": "Ending Balance"}
    run.stub(fx.STUB_401K, summary, ending="14,494.19")
    run.extract()
    expect(run, fx.EXP_401K)  # Stable value price 100, price text null; C1 holds.


def test_sc176_d_a_table_mixing_shares_and_a_bond_judges_each_row_by_its_own_price(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "BOND-MIXED")
    treasury = ("US Treasury Note", "912828XY1", "treasury_note", "4.25%", "2030-08-15", ("10,000", "99.87", "9,987.00", None), "US TREASURY NOTE")
    run.stub([*fx.STUB_BROK[:3], treasury, fx.STUB_BROK[3]], ending="27,987.50")
    run.extract()
    exp = {"tail": "|1111|USD", "value": 2798750, "checks": 6,
           "holdings": [*fx.EXP_BROK["holdings"], ("US Treasury Note", "treasury_note", "912828XY1", 998750, "10,000", 9988, "99.875", 990000)]}
    expect(run, exp)  # C1 4 + C2 1 + C3 1.
    held = next(holding for holding in run.normalized["holdings"] if holding["identifier"] == "912828XY1")
    assert (held["rate_bp"], held["maturity_date"]) == (425, "2030-08-15")  # Printed in its joined line, which it now cites.


# === SC-177: cash printed apart =================================================================================================

def test_sc177_a_cash_printed_apart_that_the_ending_value_needs_is_a_cash_holding(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-CASH")
    run.stub(fx.STUB_BROK[:3], ending="18,000.00")
    run.extract()
    exp = {**fx.EXP_BROK, "checks": 6, "holdings": [*fx.EXP_BROK["holdings"][:3], ("Cash & Cash Equivalents", "cash", None, 142394, None, None, None, None)]}
    expect(run, exp)  # C2: 16,576.06 = Total Securities (+1), and with the cash 18,000.00 (+1); C1 3 + C3 1.
    no_feature_issue(run)


def test_sc177_b_a_cash_line_inside_the_table_is_a_row_and_the_only_cash_holding(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    assert [holding["name"] for holding in run.normalized["holdings"] if holding["instrument_class"] == "cash"] == ["Cash & Sweep"]
    expect(run, fx.EXP_BROK)


def test_sc177_c_a_cash_anchor_the_table_already_covers_is_information(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-CASH-TWICE")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK, checks=run.normalized["cross_checks"])
    assert [holding["name"] for holding in run.normalized["holdings"] if holding["instrument_class"] == "cash"] == ["Cash & Sweep"]


def test_sc177_d_a_cash_anchor_that_does_not_make_the_ending_value_is_information_and_the_sum_is_an_issue(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-CASH-SHORT")
    run.stub(fx.STUB_BROK[:3], ending="18,000.00")
    run.extract()
    with run.store.connection() as db:
        account_id = fx.c_account(db, "|1111|USD", 1800000)
        fx.c_holdings(db, account_id, fx.EXP_BROK["holdings"][:3])
    fx.c_issues(Investments(run.store).valuation(run.run["publication"]["id"])["issues"], [("16,576.06", "18,000.00")])
    assert not [holding for holding in run.normalized["holdings"] if holding["instrument_class"] == "cash"]


# === SC-178: checks keep the statement in Review with issues ====================================================================

def test_sc178_a_two_printed_totals_that_disagree_with_the_holdings_are_issues_and_the_statement_waits(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-BAD")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    with run.store.connection() as db:
        account_id = fx.c_account(db, "|1111|USD", 1810000)
        fx.c_holdings(db, account_id, fx.EXP_BROK["holdings"])
    fx.c_issues(Investments(run.store).valuation(run.run["publication"]["id"])["issues"],
                [("Holdings add up to 18,000.00 USD, but the ending value is 18,100.00 USD", "a holding may be missing or misread"), ("The account summary doesn't add up:",)])
    fx.c_checks(run.normalized, 3)  # C1 only.
    assert run.normalized["issues"][1].startswith("The account summary doesn't add up:")
    assert Investments(run.store).pending()


def test_sc178_b_a_value_outside_the_range_quantity_times_price_allows_is_an_issue_and_the_printed_value_is_kept(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-C1")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    exp = {**fx.EXP_BROK, "holdings": [*fx.EXP_BROK["holdings"][:2], ("SYNTH GROWTH CO", "stock", "SYGC", 301250, "25", 12010, None, 250000),
                                       ("Cash & Sweep", "cash", None, 141394, None, None, None, None)]}
    expect(run, exp, issues=[("Holding 3", "SYNTH GROWTH CO", "quantity × price makes", "3,002.37 – 3,002.63", "3,012.50")], checks=4)  # C1 2 + C2 1 + C3 1.


def test_sc178_c_two_ending_values_take_the_first_on_the_first_page_and_a_note_names_both(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-TWOEND")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK, checks=run.normalized["cross_checks"])
    assert [note for note in run.notes if "18,100.00" in note and "18,000.00" in note]
    assert not [issue for issue in run.normalized["issues"] if "18,100.00" in issue]


# === SC-179: pages with no holding table ========================================================================================

def test_sc179_a_prose_holdings_keep_the_models_numbers_with_a_note_and_the_same_holding_ids(pdf_store, local_model, anchoring, monkeypatch):
    run = fixture(pdf_store, local_model, "IN-FLAT")
    summary = {**fx.STUB_SUMMARY, "cites": "Your account was worth"}
    stub = lambda: run.stub(fx.STUB_FLAT, summary, ending="12,500.00")  # noqa: E731
    # The seed: the previous version with the engine fault double (the new code can't reproduce v59's reading).
    monkeypatch.setattr(extraction, "EXTRACTION_VERSION", PREVIOUS)
    fault(monkeypatch)
    stub()
    seed = run.extract()
    expect(run, fx.EXP_FLAT)  # Step 1.
    with run.store.connection() as db:
        ids = db.execute("SELECT id, holding_key FROM holdings ORDER BY id").fetchall()
    monkeypatch.undo()
    stub()
    run_id, created = run.extraction.enqueue(run.doc["id"], run.parse_id, ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning"))
    assert created and run_id != seed["id"]  # Not reused: the version changed.
    run.extraction.run(run_id, Work.detached())
    run.run = run.extraction.get(run_id)
    assert run.run["status"] == "succeeded", run.run["error"]
    expect(run, fx.EXP_FLAT)  # Step 2: EXP-FLAT exactly, with the same holding ids.
    with run.store.connection() as db:
        assert db.execute("SELECT id, holding_key FROM holdings ORDER BY id").fetchall() == ids
    assert NO_TABLE in run.notes and NO_TABLE not in run.normalized["issues"]
    assert anchoring == [] and run.guesses == []
    no_grid(run)


def test_sc179_c_a_reading_saved_without_layout_is_read_like_a_scan_with_no_page_note(pdf_store, local_model, monkeypatch):
    run = fixture(pdf_store, local_model, "IN-BROK")
    original = extraction.read_result

    def without_layout(value):
        result = original(value)
        for page in result.pages:
            page.layout = None
        return result
    monkeypatch.setattr(extraction, "read_result", without_layout)
    run.evidence = without_layout(run.service.get(run.parse_id)["result"])
    run.lines = list(extraction.evidence_lines(run.evidence))
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.extract()
    expect(run, fx.EXP_BROK, checks=1)  # The model's numbers with today's citation checks, and the printed price text; today's sum check only.
    assert [note for note in run.notes if note.startswith("Page ")] == []
    no_grid(run)


def test_sc179_d_activity_keeps_the_models_values_and_the_holdings_are_the_printed_ones(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-ACTIVITY")
    activity = [run.entry("Dividend SYBX", "SYBX", None, None, None, (None, None, "45.10", None), "10/15/2026 Dividend SYBX", row_type="activity", activity_type="dividend",
                          date="2026-10-15"),
                run.entry("Deposit", None, None, None, None, (None, None, "500.00", None), "10/20/2026 Deposit", row_type="activity", activity_type="contribution",
                          contribution_source="personal", date="2026-10-20")]
    run.stub(fx.STUB_BROK_WRONG, ending="18,000.00", extra=activity)
    run.extract()
    expect(run, fx.EXP_BROK)
    with run.store.connection() as db:
        events = [tuple(row) for row in db.execute("SELECT event_date, event_type, amount_minor FROM investment_events ORDER BY event_date")]
    assert events == [("2026-10-15", "dividend", 4510), ("2026-10-20", "contribution", 50000)]
    assert [holding["name"] for holding in run.normalized["holdings"]] == [row[0] for row in fx.EXP_BROK["holdings"]]


def failed_run(run):
    """The statement extracted once more with the stub's answers; the run fails and nothing is published (today's failure, never a stored unchecked value)."""
    config = ReasoningConfig(base_url=run.local_model["config"].base_url, model="synthetic-reasoning")
    run_id, _ = run.extraction.enqueue(run.doc["id"], run.parse_id, config)
    run.extraction.run(run_id, Work.detached())
    run.run = run.extraction.get(run_id)
    assert run.run["status"] == "failed"
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM investment_events").fetchone()[0] == 0 and db.execute("SELECT count(*) FROM holdings").fetchone()[0] == 0
    return run.run["error"]


def activity_row(run, amount):
    return run.entry("Dividend SYBX", "SYBX", None, None, None, (None, None, amount, None), "10/15/2026 Dividend SYBX", row_type="activity", activity_type="dividend",
                     date="2026-10-15")


def test_sc179_d_an_activity_amount_not_printed_where_it_is_cited_keeps_todays_check_beside_a_holdings_table_and_fails_after_the_retry(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-ACTIVITY")
    run.stub(fx.STUB_BROK, ending="18,000.00", extra=[activity_row(run, "46.10")])
    run.local_model["by_schema"]["InvestmentLines"] *= 2  # The correction is answered with the same wrong amount.
    assert "amount is not printed in its cited evidence" in failed_run(run)
    assert run.asked().count("InvestmentLines") == 2  # One question and its one correction: today's behaviour, no silent drop.


def test_sc179_d_an_activity_amount_the_correction_makes_right_is_recorded_not_left_out(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-ACTIVITY")
    run.stub(fx.STUB_BROK, ending="18,000.00", extra=[activity_row(run, "46.10")])
    run.local_model["by_schema"]["InvestmentLines"].append({"entries": [*run.local_model["by_schema"]["InvestmentLines"][0]["entries"][:-1], activity_row(run, "45.10")]})
    run.extract()
    expect(run, fx.EXP_BROK)
    with run.store.connection() as db:
        assert [tuple(row) for row in db.execute("SELECT event_date, event_type, amount_minor FROM investment_events")] == [("2026-10-15", "dividend", 4510)]
    assert run.asked().count("InvestmentLines") == 2 and not [note for note in run.notes if "Dividend SYBX" in note]


# === SC-179 / FR-187: the model's ending value skips its citation check only when the printed one is sure to replace it ===================================

def summary_only_pages():
    """A text page with the account summary block (an ending anchor) and its holdings as prose: no holdings table."""
    found = fx.header() + fx.summary_items() + fx.left(560, "You held 40 shares of SYNTH TOTAL MARKET ETF worth $10,000.00 at the end of the period.")
    return [fx.page_of(found + fx.left(544, "You also held 100 shares of SYNTH GROWTH CO worth $2,500.00."))]


def summary_only(pdf_store, local_model, ending):
    run = started(pdf_store, local_model, summary_only_pages())
    run.stub(fx.STUB_FLAT, {**fx.STUB_SUMMARY, "cites": "Ending Value"}, ending=ending)
    return run


def test_sc179_an_ending_anchor_with_no_holdings_table_keeps_todays_check_on_the_models_ending_value(pdf_store, local_model):
    run = summary_only(pdf_store, local_model, "18,500.00")  # The cited line prints 18,000.00.
    assert run.evidence is not None and not investment_tables.read(run.evidence).adapted
    run.local_model["by_schema"]["InvestmentStatementSummary"] *= 2
    assert "ending_value" in failed_run(run) and run.asked().count("InvestmentStatementSummary") == 2


def test_sc179_an_ending_anchor_with_no_holdings_table_stores_the_models_ending_value_when_it_is_printed_where_it_cites(pdf_store, local_model):
    run = summary_only(pdf_store, local_model, "18,000.00")
    run.extract()
    assert run.normalized["ending_value_minor"] == 1800000 and run.asked().count("InvestmentStatementSummary") == 1


def printed_ending_lost(monkeypatch, after=None):
    """`cited_amount` finds no amount for the ending value (after the given number of finds: the guarantee held when asked and failed when copied)."""
    original, seen = extraction.cited_amount, []

    def cited_amount(part, maps, texts, anchor, name):
        if name == "ending_value":
            seen.append(name)
            if after is None or len(seen) > after:
                return None
        return original(part, maps, texts, anchor, name)
    monkeypatch.setattr(extraction, "cited_amount", cited_amount)


def test_sc170_an_ending_anchor_whose_printed_value_cannot_be_copied_keeps_todays_check_on_the_models_ending_value(pdf_store, local_model, monkeypatch):
    run = fixture(pdf_store, local_model, "IN-BROK")
    run.stub()  # The model's ending value 18,500.00 cites the Total Account Value line, which prints 18,000.00.
    run.local_model["by_schema"]["InvestmentStatementSummary"] *= 2
    printed_ending_lost(monkeypatch)
    assert "ending_value" in failed_run(run) and run.asked().count("InvestmentStatementSummary") == 2


def test_sc170_an_ending_value_the_copy_did_not_replace_after_it_was_trusted_is_checked_and_fails(pdf_store, local_model, monkeypatch):
    run = fixture(pdf_store, local_model, "IN-BROK")
    run.stub()
    printed_ending_lost(monkeypatch, after=1)
    assert "ending_value" in failed_run(run)


# === SC-180: engine failure ======================================================================================================

def test_sc180_a_a_failed_engine_reads_the_statement_like_a_scanned_one_with_a_note(pdf_store, local_model, monkeypatch, caplog, anchoring):
    run = fixture(pdf_store, local_model, "IN-BROK")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    fault(monkeypatch)
    caplog.set_level(logging.WARNING)
    run.extract()
    expect(run, fx.EXP_BROK, checks=1)  # The model's values, each printed in its cited line; SYBX's price 2346 with its text.
    assert FAILED in run.notes and FAILED not in run.normalized["issues"]
    assert anchoring == []
    no_grid(run)
    found = [record for record in caplog.records if "holding table read" in record.getMessage()]
    assert len(found) == 1 and "RuntimeError" in found[0].getMessage()
    assert not [record for record in caplog.records if any(word in record.getMessage() for word in ("SYNTH", "SYMX", "18,000.00"))]
    assert_ledger_healthy(run.store)


# === SC-185: version and existing records =======================================================================================

def seeded(pdf_store, local_model, monkeypatch, name="IN-BROK"):
    """IN-BROK recorded with the previous-version double: the version patched to v59 and the engine fault double, so the seed is the model's reading (STUB-BROK)."""
    run = fixture(pdf_store, local_model, name)
    monkeypatch.setattr(extraction, "EXTRACTION_VERSION", PREVIOUS)
    with monkeypatch.context() as patch:
        fault(patch)
        run.stub(fx.STUB_BROK, ending="18,000.00")
        run.extract()
    return run


def table_rows(db, name, drop=()):
    return [{key: value for key, value in dict(row).items() if key not in drop} for row in db.execute(f"SELECT * FROM {name} ORDER BY id")]


def test_sc185_a_the_version_moved_and_extract_again_reads_a_v59_statement_with_the_engine(pdf_store, local_model, monkeypatch):
    run = seeded(pdf_store, local_model, monkeypatch)
    assert FAILED in run.notes  # The seed is the model's reading, with the failure note.
    seed_run = run.run["id"]
    with run.store.connection() as db:
        accounts, holdings = table_rows(db, "investment_accounts", ("updated_at",)), table_rows(db, "holdings", ("updated_at",))
    monkeypatch.undo()
    assert extraction.EXTRACTION_VERSION != PREVIOUS and extraction.EXTRACTION_VERSION == "typed-extraction-v60-investment-engine"
    run.stub()
    run_id, created = run.extraction.enqueue(run.doc["id"], run.parse_id, ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning"))
    assert created and run_id != seed_run  # reused: False
    run.extraction.run(run_id, Work.detached())
    run.run = run.extraction.get(run_id)
    assert run.run["status"] == "succeeded", run.run["error"]
    expect(run, fx.EXP_BROK)
    assert FAILED not in run.notes and run.run["prompt_version"] == extraction.EXTRACTION_VERSION
    with run.store.connection() as db:  # The same account and holding ids.
        assert table_rows(db, "investment_accounts", ("updated_at",)) == accounts
        assert [{key: row[key] for key in ("id", "account_id", "holding_key", "identifier", "name")} for row in table_rows(db, "holdings")] == \
            [{key: row[key] for key in ("id", "account_id", "holding_key", "identifier", "name")} for row in holdings]


def test_sc185_b_a_statement_you_decided_is_kept_when_extract_again_reads_it_with_the_new_version(pdf_store, local_model, monkeypatch):
    run = seeded(pdf_store, local_model, monkeypatch)
    Investments(run.store).review(run.run["publication"]["id"], "verified")  # The API's review.
    with run.store.connection() as db:
        before = {name: table_rows(db, name) for name in ("investment_valuations", "holdings", "investment_events")}
    monkeypatch.undo()
    run.stub()
    run.extract()
    assert run.run["publication"]["status"] == "kept_reviewed"
    with run.store.connection() as db:
        assert {name: table_rows(db, name) for name in ("investment_valuations", "holdings", "investment_events")} == before


def test_sc185_c_the_migration_leaves_every_row_of_the_seed_as_it_was_with_the_new_column_null(pdf_store, local_model, monkeypatch):
    """Step 3 on the v59 seed's own rows: they are loaded into a library at the version before 085 and migrated."""
    run = seeded(pdf_store, local_model, monkeypatch)
    with run.store.connection() as db:
        seed = {name: table_rows(db, name) for name in ("investment_accounts", "holdings", "investment_valuations")}
    assert len(seed["investment_valuations"]) == 5
    old = sqlite3.connect(":memory:")
    old.row_factory = sqlite3.Row
    try:
        for number, path in storage.MIGRATIONS:
            if number < 85:
                old.executescript(path.read_text())
        for name, rows in seed.items():
            columns = {row[1] for row in old.execute(f"PRAGMA table_info({name})")}
            for row in rows:  # What the previous version stored: no printed price text.
                found = {key: value for key, value in row.items() if key in columns}
                old.execute(f"INSERT INTO {name}({','.join(found)}) VALUES({','.join('?' * len(found))})", tuple(found.values()))
        old.commit()
        before = [dict(row) for row in old.execute("SELECT * FROM investment_valuations ORDER BY id")]
        storage.apply_migrations(old, 84)
        after = [dict(row) for row in old.execute("SELECT * FROM investment_valuations ORDER BY id")]
        assert [row.pop("price_text") for row in after] == [None] * 5 and after == before
        assert [dict(row) for row in old.execute("SELECT * FROM holdings ORDER BY id")] == seed["holdings"]
    finally:
        old.close()


# === SC-186: determinism ========================================================================================================

def state_of(run):
    """The stored rows of the file's statements, ids included (the run and `updated_at` they were written by excepted), and the saved result's notes, issues, guesses and
    evidence."""
    with run.store.connection() as db:
        rows = {name: table_rows(db, name, ("updated_at", "extraction_run_id", "created_at")) for name in ("investment_accounts", "holdings", "investment_valuations",
                                                                                                           "record_corrections", "financial_evidence_links",
                                                                                                           "document_segments", "investment_events")}
        rows["created_at"] = [row[0] for row in db.execute("SELECT created_at FROM investment_valuations ORDER BY id")]
    result = run.run["result"]
    return rows, (run.notes, run.normalized["issues"], run.guesses, result["rows"], result.get("summary_cell_evidence"),
                  [holding["locator"] for holding in run.normalized["holdings"]])


@pytest.mark.parametrize("name, summary, ending, holdings", [
    ("IN-BROK-STRAY", None, "18,000.00", fx.STUB_BROK),
    ("IN-TWIN", {"institution": "SYNTH RETIREMENT PLAN", "account_name": "Retirement Plan", "reference": "5555", "cites": "Ending Balance"}, "7,000.00",
     [("SYNTH FUND A", None, "mutual_fund", None, None, ("1.000", "1.00", "1.00", None), "SYNTH FUND A"),
      ("SYNTH FUND B", None, "mutual_fund", None, None, ("2.000", "2.00", "2.00", None), "SYNTH FUND B")]),
    ("IN-BROK-CASH", None, "18,000.00", fx.STUB_BROK[:3])])
def test_sc186_single_a_second_run_on_the_same_reading_is_identical(pdf_store, local_model, name, summary, ending, holdings):
    run = fixture(pdf_store, local_model, name)
    run.stub(holdings, summary, ending=ending)
    run.extract()
    first, asked = state_of(run), run.asked()
    assert first[1][0] or first[1][2] or name == "IN-BROK-CASH"  # The stray's note, the twin's guess; the cash line is a holding.
    def engine(): return (lambda found: (found.reading, found.roles, found.guesses, found.notes, found.summary, found.cash_apart))(investment_tables.read(run.evidence))  # noqa: E704
    assert engine() == engine()  # Engine-level reads run twice are equal.
    run.stub(holdings, summary, ending=ending)
    run.extract(force=True)
    assert run.asked() == asked  # The same schemas and count: the engine adds none (C-model-calls).
    assert state_of(run) == first
    assert_ledger_healthy(run.store)


# === Duplicate capture ==========================================================================================================

def test_duplicate_brok_dropped_twice_is_one_file_one_account_and_one_value(pdf_store, local_model):
    inbox, store = pdf_store
    run = fixture(pdf_store, local_model, "IN-BROK")
    make_pdf(inbox / "copy.pdf", fx.FIXTURES["IN-BROK"]())
    assert store.job(scan_inbox(store))["counts"] == {"duplicate": 1, "unchanged": 1}  # The second copy has the same bytes: a duplicate link, as today.
    run.stub()
    run.extract()
    expect(run, fx.EXP_BROK)
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM blobs").fetchone()[0] == 1 and db.execute("SELECT count(*) FROM investment_accounts").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM investment_valuations WHERE holding_id IS NULL").fetchone()[0] == 1


# === SL-06: several accounts in one file ==========================================================================================
#
# SC-182 (1 – 5), SC-180 (b), SC-186 for IN-MULTI and the contract's retry, duplicate-capture, restart, concurrent and split-then-read-as-one variants, each through the real
# services with the contract's doubles (`local_model` by schema: one answer per part, in file order). Every expected value is a literal of `investment_engine_fixtures`.

SPLIT_ISSUE_START = "This statement may hold more than one account ("
SPLIT_ISSUE_END = "its holdings were read as one account. Check them."


def on_page(run, page, text, quote=None):
    """Evidence citing the line of `page` that starts with (or holds) `text`: a part's model answers cite only its own pages."""
    line = next(line for line in run.lines if line.id.startswith(f"page-{page}-") and (line.text.startswith(text) or text in line.text))
    return [{"line_id": line.id, "quote": quote or line.text}]


def part_summary(run, page, name, reference, ending, cites="Total Account Value"):
    """One part's investment summary answer, every field citing a line of its own page."""
    field = lambda value, label, quote=None: {"value": value, "status": "proposed", "evidence": on_page(run, page, label, quote or value)}  # noqa: E731
    return {"institution": field("SYNTH BROKERAGE", "SYNTH BROKERAGE"), "account_name": field(name, "Account Number", name),
            "account_reference": field(reference, "Account Number", reference), "period_end": field("2026-10-31", "Statement Period", "10/31/2026"),
            "ending_value": field(ending, cites), "currency": field("USD", "SYNTH BROKERAGE", "SYNTH BROKERAGE")}


def part_entries(run, page, holdings):
    """One part's holding rows answer, each citing its row's line on `page`."""
    empty = {"activity_type": None, "contribution_source": None, "date": None}
    return {"entries": [{"row_type": "holding", "description": description, "identifier": identifier, "instrument_class": kind, **empty, "quantity": numbers[0], "price": numbers[1],
                         "amount": numbers[2], "cost_basis": numbers[3], "rate": rate, "maturity_date": maturity, "evidence": on_page(run, page, cites)}
                        for description, identifier, kind, rate, maturity, numbers, cites in holdings]}


def classified(run, summary):
    return {"document_type": "investment_statement", "evidence": on_page(run, 1, "SYNTH BROKERAGE"), "issuer": summary["institution"], "document_date": summary["period_end"]}


PRINTED_SYSP = [("SYNTH S&P 500 INDEX", "SYSP", "etf", None, None, ("10", "525.00", "5,250.00", None), "SYNTH S&P 500 INDEX")]


def multi_stub(run, second=None, first=None, second_holdings=None):
    """STUB-MULTI: one classification; part 0 is STUB-BROK (account name Individual, citing page 2), part 1 the Roth IRA's one holding with its numbers wrong, citing page 3."""
    one = part_summary(run, 2, "Individual", "1111", "18,000.00")
    two = second or part_summary(run, 3, "Roth IRA", "2222", fx.STUB_MULTI_SECOND["ending"])
    run.local_model["by_schema"] = {"Classification": [classified(run, one)], "InvestmentStatementSummary": [one, two],
                                    "InvestmentLines": [part_entries(run, 2, first or fx.STUB_BROK), part_entries(run, 3, second_holdings or fx.STUB_MULTI_SECOND["holdings"])]}
    run.before = len(run.local_model["requests"])


def one_account_stub(run, page=2):
    """IN-MULTI-UNSURE's stub, and the failed engine's: one summary (reference 1111, ending 18,000.00) and the five holdings, each citing its own page. SYSP's numbers are the
    printed ones: a failed engine's reading keeps the model's, each of which must be printed where it cites."""
    one = part_summary(run, page, "Individual", "1111", "18,000.00")
    entries = part_entries(run, 2, fx.STUB_BROK)["entries"] + part_entries(run, 3, PRINTED_SYSP)["entries"]
    run.local_model["by_schema"] = {"Classification": [classified(run, one)], "InvestmentStatementSummary": [one], "InvestmentLines": [{"entries": entries}]}
    run.before = len(run.local_model["requests"])


def segments_in(run):
    with run.store.connection() as db:
        return [tuple(row) for row in db.execute("SELECT ordinal,first_line_id,last_line_id,status,source FROM document_segments WHERE document_id=? ORDER BY ordinal", (run.doc["id"],))]


def part_of(run, ordinal):
    """The saved result (normalized record) and publication of the file's `ordinal`-th statement."""
    return run.run["result"]["segments"][ordinal], run.run["publication"]["segments"][ordinal]


def expect_part(run, ordinal, exp, issues=(), checks=None):
    """C-account, C-holdings, C-issues, C-checks and C-money for one statement of a split file."""
    result, published = part_of(run, ordinal)
    with run.store.connection() as db:
        account_id = fx.c_account(db, exp["tail"], exp["value"])
        fx.c_holdings(db, account_id, exp["holdings"])
        fx.c_money(db)
    assert published["account_id"] == account_id
    fx.c_issues(Investments(run.store).valuation(published["id"])["issues"], list(issues))
    fx.c_checks(result["normalized"], exp["checks"] if checks is None else checks)
    return account_id


def counts(run):
    with run.store.connection() as db:
        return {name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in ("investment_accounts", "holdings", "investment_valuations", "document_segments", "blobs")}


def multi(pdf_store, local_model, name="IN-MULTI", stub=True):
    run = fixture(pdf_store, local_model, name)
    if stub:
        multi_stub(run)
    return run


def starts_of(run):
    """The first line of each page: the user's split starts for IN-MULTI's three pages (page 1 belongs to part 0 here, as in the engine's split)."""
    return [next(line.id for line in run.lines if line.id.startswith(f"page-{page}-") and line.text.strip()) for page in (1, 2, 3)]


# --- SC-182 step 1: IN-MULTI is two statements -----------------------------------------------------------------------------------------------------------------

def test_sc182_step1_engine_level_two_account_parts_on_pages_2_and_3_and_page_1_is_the_households_other_table(pdf_store, local_model):
    run = multi(pdf_store, local_model)
    lines = [line for line in run.lines if line.text.strip()]
    found = investment_tables.account_parts(investment_tables.read(run.evidence), lines)
    assert found.certain and found.reason is None
    assert [(part.last_four, part.pages) for part in found.parts] == [("1111", [2]), ("2222", [3])]  # The accounts' pages are 2 and 3 ...
    assert found.parts[0].first_line_id == lines[0].id and found.parts[1].first_line_id.startswith("page-3-")  # ... and page 1 (the preamble) lies in part 0's lines (G10).
    whole = investment_tables.read(run.evidence)
    assert [(table.kind, table.pages) for table in whole.reading.other_tables if table.kind == "household"] == [("household", [1])]
    assert {row.page for table in whole.reading.tables for row in table.rows} == {2, 3}  # No holding row from page 1.
    for part in found.parts:  # Each part is read on its own lines: its tables, rows, anchors and keys lie only on its own pages (part 0 also holds page 1's lines).
        own = investment_tables.for_lines(whole, investment_tables.part_line_ids(lines, part))
        pages = {1, *part.pages} if part is found.parts[0] else set(part.pages)  # The preamble's lines are part 0's own.
        assert {row.page for table in own.reading.tables for row in table.rows} <= set(part.pages)  # The household's rows are no holdings.
        assert {anchor.page for anchor in own.reading.anchors} <= pages
        assert {(anchor.page, anchor.kind) for anchor in own.reading.anchors if anchor.page == 1} <= {(1, "other_total")}  # Page 1's `Total` is information only.
        assert {key.page for key in own.reading.keys} <= pages
        assert [key.last_four for key in own.reading.keys] == [part.last_four]
    assert {anchor.page for anchor in investment_tables.for_lines(whole, investment_tables.part_line_ids(lines, found.parts[1])).reading.anchors} == {3}


def test_sc182_step1_in_multi_is_two_statements_each_read_on_its_own_lines_with_its_own_checks_and_the_split_note(pdf_store, local_model, anchoring):
    run = multi(pdf_store, local_model)
    run.extract()
    assert run.asked() == ["Classification", "InvestmentStatementSummary", "InvestmentLines", "InvestmentStatementSummary", "InvestmentLines"]  # C-model-calls: no per-part one.
    assert anchoring == []
    first, second = (part_of(run, ordinal)[0]["normalized"] for ordinal in (0, 1))
    expect_part(run, 0, fx.EXP_MULTI[0])  # Account 1111: ending 18,000.00, the four holdings; C1 3 + C2 1 + the household's 18,000.00 match.
    expect_part(run, 1, fx.EXP_MULTI[1])  # Account 2222: SYSP from its own cells, 5,250.00; C1 1 + C2 1 + the household's 5,250.00 match.
    for normalized in (first, second):
        # C-note: it was split into two accounts. The plan's wording (P9) says so as "holds 2 accounts, so each was read as its own statement"; the fixtures' literal word
        # `split` (SPLIT_NOTE_FACTS) isn't in it, so the facts are checked as that wording.
        assert any("2 accounts" in note and "each was read as its own statement" in note for note in normalized.get("notes", [])), normalized.get("notes", [])
        assert not [issue for issue in normalized["issues"] if "split" in issue or "account" in issue.lower()]
        assert extraction.SPLIT_NOTE not in [*normalized.get("notes", []), *normalized["issues"]]  # The receipt split note is not this kind's.
    assert extraction.INVESTMENT_SPLIT_NOTE.format(count=2) == "This file holds 2 accounts, so each was read as its own statement."
    # Each statement's values, the printed ones: account 2222's SYSP is its printed 5,250.00, never the model's 5,720.00, and part 0 has no holding of page 3.
    assert [holding["name"] for holding in first["holdings"]] == [row[0] for row in fx.EXP_BROK["holdings"]]
    assert [holding["name"] for holding in second["holdings"]] == ["SYNTH S&P 500 INDEX"]
    # C-segments(2): ordinals 0, 1, every line of the account pages in exactly one range, page 1 in segment 0 (G10); the split is not confirmed.
    segments = segments_in(run)
    assert [(ordinal, status, source) for ordinal, _, _, status, source in segments] == [(0, "proposed", "model"), (1, "proposed", "model")]
    ids = [line.id for line in run.lines if line.text.strip()]
    assert [ids.index(segment[1]) for segment in segments][0] == 0 and ids[ids.index(segments[1][1]) - 1] == segments[0][2] and segments[1][2] == ids[-1]
    assert segments[1][1].startswith("page-3-") and segments[0][2].startswith("page-2-")
    shown = run.extraction.split(run.doc["id"])
    assert shown["confirmed"] is False and [(row["ordinal"], row["kind"]) for row in shown["segments"]] == [(0, "investment_statement"), (1, "investment_statement")]
    assert counts(run)["investment_accounts"] == 2 and counts(run)["document_segments"] == 2
    assert_ledger_healthy(run.store)


def test_sc182_step1_each_part_is_published_from_its_own_pages_the_second_never_cites_page_2_and_the_first_never_cites_page_3(pdf_store, local_model):
    run = multi(pdf_store, local_model)
    run.extract()
    for ordinal, pages in ((0, {1, 2}), (1, {3})):
        result, _ = part_of(run, ordinal)
        cited = {extraction.line_page(line_id) for holding in result["normalized"]["holdings"] for line_id in holding["locator"]["line_ids"]}
        cited |= {extraction.line_page(reference["line_id"]) for reference in result["summary_cell_evidence"].values()}
        assert cited and cited <= pages, (ordinal, cited)
        assert result["summary_cell_evidence"]["ending_value"]["line_id"].startswith(f"page-{2 if ordinal == 0 else 3}-")
        assert result["normalized"]["ending_value_minor"] == (1800000, 525000)[ordinal]  # Part 1's ending value is never page 2's 18,000.00.


def test_sc182_step1_a_split_part_is_the_account_its_own_printed_key_names_whatever_the_models_reference_says(pdf_store, local_model):
    """D-P2: the part's account is the last four of its own first printed key line; a reference the model left out (or got wrong) changes nothing."""
    run = multi(pdf_store, local_model)
    one, two = part_summary(run, 2, "Individual", "1111", "18,000.00"), part_summary(run, 3, "Roth IRA", "2222", "5,250.00")
    for summary in (one, two):  # Neither part's reference is read: the account names come from the printed keys alone.
        summary["account_reference"] = {"value": None, "status": "missing", "evidence": []}
    multi_stub(run, second=two)
    run.local_model["by_schema"]["InvestmentStatementSummary"][0] = one
    run.extract()
    expect_part(run, 0, fx.EXP_MULTI[0])
    expect_part(run, 1, fx.EXP_MULTI[1])
    assert counts(run)["investment_accounts"] == 2
    assert [part_of(run, ordinal)[0]["normalized"]["last_four"] for ordinal in (0, 1)] == ["1111", "2222"]


# --- SC-182 step 2: the uncertain split reads as one statement with the issue ---------------------------------------------------------------------------------------

def uncertain_issue(issues):
    found = [issue for issue in issues if issue.startswith(SPLIT_ISSUE_START)]
    assert len(found) == 1 and found[0].endswith(SPLIT_ISSUE_END), issues
    return found[0]


def test_sc182_step2_in_multi_unsure_is_one_statement_with_the_issue_and_five_holdings_never_merged_silently(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-MULTI-UNSURE")
    one_account_stub(run)
    run.extract()
    assert run.asked() == ["Classification", "InvestmentStatementSummary", "InvestmentLines"]
    assert segments_in(run) == [] and "segments" not in run.run["result"]  # C-segments(1): one statement, no segment row.
    issue = uncertain_issue(run.normalized["issues"])
    assert "1111" in issue and "2222" in issue and "pages" in issue
    with run.store.connection() as db:
        accounts = db.execute("SELECT account_key FROM investment_accounts").fetchall()
        assert len(accounts) == 1 and accounts[0][0].endswith("|1111|USD")  # No second investment account.
        names = sorted(row[0] for row in db.execute("SELECT h.name FROM holdings h"))
    assert names == sorted(["SYNTH TOTAL MARKET ETF", "SYNTH BOND INDEX FUND", "SYNTH GROWTH CO", "Cash & Sweep", "SYNTH S&P 500 INDEX"])
    assert issue in Investments(run.store).valuation(run.run["publication"]["id"])["issues"]
    assert not [note for note in run.notes if "accounts, so each was read" in note]  # Not split, so no split note.
    assert run.extraction.split(run.doc["id"])["segments"] == []
    assert_ledger_healthy(run.store)


# --- SC-182 step 3: your split wins ---------------------------------------------------------------------------------------------------------------------------

def test_sc182_step3_your_split_wins_raises_no_issue_and_extract_again_keeps_it(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-MULTI-UNSURE")
    one_account_stub(run)
    run.extract()
    uncertain_issue(run.normalized["issues"])
    start = next(line.id for line in run.lines if line.id.startswith("page-3-") and line.text.strip())
    parse_id = run.extraction.set_split(run.doc["id"], [start])  # PUT /api/documents/{id}/segments with a start at page 3's first line.
    assert parse_id == run.parse_id
    multi_stub(run)
    run.extract(force=True)
    assert run.asked() == ["Classification", "InvestmentStatementSummary", "InvestmentLines", "InvestmentStatementSummary", "InvestmentLines"]
    expect_part(run, 0, fx.EXP_MULTI[0])  # Accounts |1111| and |2222|: page 3's part is 2222 (its first key), not the `Linked ... 1111` printed below it.
    expect_part(run, 1, fx.EXP_MULTI[1])
    for ordinal in (0, 1):
        normalized = part_of(run, ordinal)[0]["normalized"]
        assert not [issue for issue in normalized["issues"] if issue.startswith(SPLIT_ISSUE_START)]
        assert not [note for note in normalized.get("notes", []) if "accounts, so each was read" in note]  # A split you made carries no note about the split.
    assert [(ordinal, status, source) for ordinal, _, _, status, source in segments_in(run)] == [(0, "confirmed", "user"), (1, "confirmed", "user")]
    first = segments_in(run)
    # Extract again keeps your split: the same ranges, the same accounts, no second pair of accounts.
    multi_stub(run)
    run.extract(force=True)
    assert segments_in(run) == first and run.run["publication"]["split_confirmed"] is True
    assert counts(run)["investment_accounts"] == 2
    expect_part(run, 0, fx.EXP_MULTI[0])
    expect_part(run, 1, fx.EXP_MULTI[1])
    assert_ledger_healthy(run.store)


# --- SC-182 step 4: variants of uncertainty --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["MULTI-NO-TOTAL", "MULTI-SAME-KEY"])
def test_sc182_step4_a_part_with_no_ending_value_or_two_parts_with_the_same_key_read_as_one_statement_with_the_issue(pdf_store, local_model, name):
    run = fixture(pdf_store, local_model, name)
    one_account_stub(run)
    run.extract()
    uncertain_issue(run.normalized["issues"])
    assert segments_in(run) == [] and run.asked() == ["Classification", "InvestmentStatementSummary", "InvestmentLines"]
    with run.store.connection() as db:
        assert [row[0][-9:] for row in db.execute("SELECT account_key FROM investment_accounts")] == ["|1111|USD"]  # Never merged silently into two, never a second account.
    assert not [note for note in run.notes if "accounts, so each was read" in note]
    assert_ledger_healthy(run.store)


def test_sc182_step4_an_uncertain_split_is_the_same_whenever_it_is_read_again(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-MULTI-UNSURE")
    one_account_stub(run)
    run.extract()
    before = (run.normalized["issues"], counts(run))
    one_account_stub(run)
    run.extract(force=True)
    assert (run.normalized["issues"], counts(run)) == before and len([i for i in run.normalized["issues"] if i.startswith(SPLIT_ISSUE_START)]) == 1


# --- SC-182 step 5: the key words ----------------------------------------------------------------------------------------------------------------------------------

def test_sc182_step5_the_account_key_words_are_the_same_key_and_a_bare_account_line_is_none():
    from home_manager.documents import holding_tables
    assert [holding_tables.key_of_line(text) for text in ("Account Number XXXX-1111", "Account No. XXXX-1111", "Account # XXXX-1111")] == ["1111"] * 3
    assert holding_tables.key_of_line("Account XXXX-1111 Individual") is None  # G10: page 1's household lines are no key.


def test_sc182_step5_a_file_whose_only_account_lines_are_bare_is_one_statement_with_no_issue_and_no_split(pdf_store, local_model):
    """IN-MULTI's page 1 prints `Account XXXX-1111 ...` lines: were they keys, the file would print four; with two real keys it still splits in two, not four."""
    run = multi(pdf_store, local_model)
    lines = [line for line in run.lines if line.text.strip()]
    assert len(investment_tables.read(run.evidence).raw.keys) == 2 and len(investment_tables.account_parts(investment_tables.read(run.evidence), lines).parts) == 2


# --- CR1-3 (FR-191): the engine raising after the first read is the engine failed -------------------------------------------------------------------------

def raising(monkeypatch, name):
    def raises(*args, **kwargs):
        raise RuntimeError("injected engine fault")
    monkeypatch.setattr(investment_tables, name, raises)


def failed_like_a_scan(run, caplog):
    """The failure note as a record note (no issue), one `log_failure` record of the class and no document text, and no engine table in any request."""
    assert FAILED in run.notes and FAILED not in run.normalized["issues"]
    no_grid(run)
    found = [record for record in caplog.records if "holding table read" in record.getMessage()]
    assert len(found) == 1 and "RuntimeError" in found[0].getMessage()
    assert not [record for record in caplog.records if any(word in record.getMessage() for word in ("SYNTH", "SYMX", "18,000.00", "5,250.00"))]
    assert_ledger_healthy(run.store)


def test_cr1_3_a_part_read_that_raises_reads_the_statement_like_a_scan_with_the_note(pdf_store, local_model, monkeypatch, caplog):
    run = fixture(pdf_store, local_model, "IN-BROK")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    raising(monkeypatch, "for_lines")
    caplog.set_level(logging.WARNING)
    run.extract()
    expect(run, fx.EXP_BROK, checks=1)  # The model's values, each printed in its cited line, as for a failed first read.
    failed_like_a_scan(run, caplog)


def test_cr1_3_a_table_choice_that_raises_discards_the_engine_s_decisions_and_reads_the_statement_like_a_scan_with_the_note(pdf_store, local_model, monkeypatch, caplog):
    run = fixture(pdf_store, local_model, "IN-BROK")
    run.stub(fx.STUB_BROK, ending="18,000.00")
    run.local_model["by_schema"] = {name: replies * 2 for name, replies in run.local_model["by_schema"].items()}  # The statement is read again, so each question is asked again.
    raising(monkeypatch, "choose")
    caplog.set_level(logging.WARNING)
    run.extract()
    expect(run, fx.EXP_BROK, checks=1)
    failed_like_a_scan(run, caplog)


def test_cr1_3_an_account_split_that_raises_reads_in_multi_as_one_statement_with_the_note_and_no_split(pdf_store, local_model, monkeypatch, caplog):
    run = fixture(pdf_store, local_model, "IN-MULTI")
    one_account_stub(run)
    raising(monkeypatch, "account_parts")
    caplog.set_level(logging.WARNING)
    run.extract()
    assert segments_in(run) == [] and "segments" not in run.run["result"] and run.asked() == ["Classification", "InvestmentStatementSummary", "InvestmentLines"]
    failed_like_a_scan(run, caplog)


def test_cr1_3_a_part_read_that_raises_keeps_your_own_split_and_reads_each_part_like_a_scan_with_the_note(pdf_store, local_model, monkeypatch):
    run = fixture(pdf_store, local_model, "IN-MULTI")
    multi_stub(run)
    run.extract()
    start = next(line.id for line in run.lines if line.id.startswith("page-3-") and line.text.strip())
    run.extraction.set_split(run.doc["id"], [start])
    raising(monkeypatch, "for_lines")
    multi_stub(run, second_holdings=PRINTED_SYSP)
    run.local_model["by_schema"] = {name: replies * 2 for name, replies in run.local_model["by_schema"].items()}
    run.extract(force=True)
    assert [(ordinal, source) for ordinal, _, _, _, source in segments_in(run)] == [(0, "user"), (1, "user")]
    for ordinal in (0, 1):
        assert FAILED in part_of(run, ordinal)[0]["normalized"]["notes"]


# --- CR1-4 (A4): each account of a file is judged by its own currency ---------------------------------------------------------------------------------------

def test_cr1_4_a_usd_account_in_a_file_read_in_the_home_currency_kwd_keeps_its_quantity_and_price_from_its_headless_columns(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-MULTI-KWD")
    first = part_summary(run, 2, "Individual", "1111", "18,000.00")
    second = part_summary(run, 3, "Roth IRA", "2222", "11.31")
    fractions = [(label, symbol, "etf", None, None, ("1", "1.00", "1.00", None), label) for label, symbol, *_ in fx.KWD_FRACTIONS]  # The model's numbers are wrong; the printed ones are used.
    run.local_model["by_schema"] = {"Classification": [classified(run, first)], "InvestmentStatementSummary": [first, second],
                                    "InvestmentLines": [part_entries(run, 2, fx.STUB_BROK), part_entries(run, 3, fractions)]}
    run.before = len(run.local_model["requests"])
    run.extract(home="KWD")
    holdings = part_of(run, 1)[0]["normalized"]["holdings"]
    assert [(holding["quantity"], holding["price_minor"], holding["value_minor"]) for holding in holdings] == [("0.125", 1005, 126), ("0.375", 1005, 377), ("0.625", 1005, 628)]
    assert part_of(run, 1)[0]["normalized"]["cross_checks"] == 5  # C1 3 + C2 1 + the household's 11.31 match.


def test_cr2_1_a_usd_account_first_in_a_file_whose_cover_prints_kwd_keeps_its_quantity_and_price_because_the_household_page_is_not_its_currency(pdf_store, local_model):
    """CR2-1 (A4, FR-182, FR-193): the first part's lines include the household cover; its `Household reporting currency KWD` must not make the account's own USD a second code."""
    run = fixture(pdf_store, local_model, "IN-MULTI-KWD-FIRST")
    first = part_summary(run, 2, "Roth IRA", "2222", "11.31", cites="11.31")  # The headless page prints its total apart from its label.
    second = part_summary(run, 3, "Individual", "1111", "18,000.00")
    fractions = [(label, symbol, "etf", None, None, ("1", "1.00", "1.00", None), label) for label, symbol, *_ in fx.KWD_FRACTIONS]  # The model's numbers are wrong; the printed ones are used.
    run.local_model["by_schema"] = {"Classification": [classified(run, first)], "InvestmentStatementSummary": [first, second],
                                    "InvestmentLines": [part_entries(run, 2, fractions), part_entries(run, 3, fx.STUB_BROK)]}
    run.before = len(run.local_model["requests"])
    run.extract(home="KWD")
    holdings = part_of(run, 0)[0]["normalized"]["holdings"]
    assert [(holding["quantity"], holding["price_minor"], holding["value_minor"]) for holding in holdings] == [("0.125", 1005, 126), ("0.375", 1005, 377), ("0.625", 1005, 628)]


# --- SC-180 (b): an engine failure reads every part like a scan and the file is not split ------------------------------------------------------------------

def test_sc180_b_a_failed_engine_reads_in_multi_as_one_statement_with_the_failure_note_and_no_split(pdf_store, local_model, monkeypatch, caplog, anchoring):
    run = fixture(pdf_store, local_model, "IN-MULTI")
    one_account_stub(run)
    fault(monkeypatch)
    caplog.set_level(logging.WARNING)
    run.extract()
    assert run.asked() == ["Classification", "InvestmentStatementSummary", "InvestmentLines"]  # One statement: one summary and one rows question.
    assert segments_in(run) == [] and "segments" not in run.run["result"] and run.extraction.split(run.doc["id"])["segments"] == []
    assert FAILED in run.notes and FAILED not in run.normalized["issues"]  # The failure note, as a record note.
    assert not [note for note in run.notes if "accounts, so each was read" in note] and not [i for i in run.normalized["issues"] if i.startswith(SPLIT_ISSUE_START)]
    with run.store.connection() as db:
        assert [row[0][-9:] for row in db.execute("SELECT account_key FROM investment_accounts")] == ["|1111|USD"]  # One account (the values are not asserted: G12).
    assert anchoring == []
    no_grid(run)
    found = [record for record in caplog.records if "holding table read" in record.getMessage()]
    assert len(found) == 1 and "RuntimeError" in found[0].getMessage()  # One `log_failure` record for the file.
    assert not [record for record in caplog.records if any(word in record.getMessage() for word in ("SYNTH", "SYMX", "18,000.00", "5,250.00"))]
    assert_ledger_healthy(run.store)


def test_sc180_b_the_split_rule_is_not_asked_of_a_failed_engine_even_when_the_rule_alone_could_split(pdf_store, local_model, monkeypatch):
    """The rule's split needs the engine's keys; with the engine failed the parts are never decided, so a spy on `account_parts` is never called."""
    run = fixture(pdf_store, local_model, "IN-MULTI")
    one_account_stub(run)
    fault(monkeypatch)
    calls = []
    monkeypatch.setattr(investment_tables, "account_parts", lambda *args, **kwargs: calls.append(args))
    run.extract()
    assert calls == [] and segments_in(run) == []


def test_sc180_b_your_own_split_is_kept_when_the_engine_fails_and_each_part_is_read_like_a_scan_with_the_failure_note(pdf_store, local_model, monkeypatch):
    """A split you made is yours and is never deleted by a failure; the engine's failure only means each part is read from the reading's values, with the note."""
    run = fixture(pdf_store, local_model, "IN-MULTI")
    multi_stub(run)
    run.extract()
    start = next(line.id for line in run.lines if line.id.startswith("page-3-") and line.text.strip())
    run.extraction.set_split(run.doc["id"], [start])
    fault(monkeypatch)
    multi_stub(run, second_holdings=PRINTED_SYSP)  # A failed engine keeps the model's numbers, each of which must be printed where it cites.
    run.extract(force=True)
    assert [(ordinal, source) for ordinal, _, _, _, source in segments_in(run)] == [(0, "user"), (1, "user")]
    for ordinal in (0, 1):
        assert FAILED in part_of(run, ordinal)[0]["normalized"]["notes"]
    assert_ledger_healthy(run.store)


# --- SC-186 for IN-MULTI: determinism ---------------------------------------------------------------------------------------------------------------------------

def multi_state(run):
    """The stored rows of the file's statements (ids included; the run and `updated_at` they were written by excepted) and each part's notes, issues, guesses and evidence."""
    with run.store.connection() as db:
        rows = {name: table_rows(db, name, ("updated_at", "extraction_run_id", "created_at"))
                for name in ("investment_accounts", "holdings", "investment_valuations", "record_corrections", "financial_evidence_links", "document_segments", "investment_events")}
        rows["created_at"] = [row[0] for row in db.execute("SELECT created_at FROM investment_valuations ORDER BY id")]
    parts = []
    for ordinal in (0, 1):
        result, _ = part_of(run, ordinal)
        normalized = result["normalized"]
        parts.append((normalized.get("notes", []), normalized["issues"], (normalized.get("details") or {}).get("guesses", []), result["rows"], result.get("summary_cell_evidence"),
                      [holding["locator"] for holding in normalized["holdings"]], normalized["cross_checks"]))
    return rows, parts, run.run["result"]["split_notes"], run.run["publication"]["split_confirmed"]


def test_sc186_multi_a_second_run_on_the_same_reading_is_identical_and_the_engine_adds_no_model_call(pdf_store, local_model):
    run = multi(pdf_store, local_model)
    run.extract()
    first, asked = multi_state(run), run.asked()
    assert first[0]["document_segments"] and len(first[0]["investment_accounts"]) == 2
    def engine(): return (lambda found: (found.reading, found.roles, found.guesses, found.notes, found.summary, found.cash_apart))(investment_tables.read(run.evidence))  # noqa: E704
    assert engine() == engine()  # Engine-level reads run twice are equal.
    lines = [line for line in run.lines if line.text.strip()]
    assert investment_tables.account_parts(investment_tables.read(run.evidence), lines) == investment_tables.account_parts(investment_tables.read(run.evidence), lines)
    multi_stub(run)
    run.extract(force=True)
    assert run.asked() == asked  # The same schemas and count (C-model-calls).
    assert multi_state(run) == first
    assert_ledger_healthy(run.store)


# --- The contract's variants across scenarios ----------------------------------------------------------------------------------------------------------------------

def failing_second_summary(run):
    """STUB-MULTI whose part 1 summary is a model error: two answers that are no summary (the question, then its one correction)."""
    multi_stub(run)
    run.local_model["by_schema"]["InvestmentStatementSummary"] = [run.local_model["by_schema"]["InvestmentStatementSummary"][0], {"unusable": True}, {"unusable": True}]


def test_multi_retry_a_failed_run_publishes_nothing_and_extract_again_is_exactly_the_clean_end_state(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-MULTI")
    failing_second_summary(run)
    config = ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning")
    run_id, _ = run.extraction.enqueue(run.doc["id"], run.parse_id, config)
    run.extraction.run(run_id, Work.detached())
    failed = run.extraction.get(run_id)
    assert failed["status"] == "failed" and "Nothing from this document was published" in failed["error"]
    assert counts(run) == {"investment_accounts": 0, "holdings": 0, "investment_valuations": 0, "document_segments": 0, "blobs": 1}
    multi_stub(run)
    run.extract()  # Extract again with working stubs.
    expect_part(run, 0, fx.EXP_MULTI[0])
    expect_part(run, 1, fx.EXP_MULTI[1])
    assert counts(run)["investment_accounts"] == 2 and counts(run)["document_segments"] == 2  # No duplicate segment or account.
    assert [(ordinal, status, source) for ordinal, _, _, status, source in segments_in(run)] == [(0, "proposed", "model"), (1, "proposed", "model")]
    assert run.asked() == ["Classification", "InvestmentStatementSummary", "InvestmentLines", "InvestmentStatementSummary", "InvestmentLines"]
    assert_ledger_healthy(run.store)


def test_multi_duplicate_capture_in_multi_dropped_twice_is_one_file_two_accounts_and_two_values(pdf_store, local_model):
    inbox, store = pdf_store
    run = fixture(pdf_store, local_model, "IN-MULTI")
    make_pdf(inbox / "copy.pdf", fx.FIXTURES["IN-MULTI"]())
    assert store.job(scan_inbox(store))["counts"] == {"duplicate": 1, "unchanged": 1}  # The same bytes: a duplicate link, as today.
    multi_stub(run)
    run.extract()
    expect_part(run, 0, fx.EXP_MULTI[0])
    expect_part(run, 1, fx.EXP_MULTI[1])
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM blobs").fetchone()[0] == 1 and db.execute("SELECT count(*) FROM investment_accounts").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM investment_valuations WHERE holding_id IS NULL").fetchone()[0] == 2
    assert_ledger_healthy(store)


def test_multi_restart_a_run_stopped_after_reading_and_before_publishing_is_recovered_and_read_again_to_the_clean_end_state(pdf_store, local_model, monkeypatch):
    run = fixture(pdf_store, local_model, "IN-MULTI")
    multi_stub(run)
    config = ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning")
    run_id, _ = run.extraction.enqueue(run.doc["id"], run.parse_id, config)

    def stopped(*args, **kwargs):
        raise KeyboardInterrupt  # The process stops: nothing catches it, so the run stays "running".

    with monkeypatch.context() as patch:
        patch.setattr(ExtractionService, "record", stopped)
        with pytest.raises(KeyboardInterrupt):
            run.extraction.run(run_id, Work.detached())
    assert run.extraction.get(run_id)["status"] == "running"
    assert counts(run) == {"investment_accounts": 0, "holdings": 0, "investment_valuations": 0, "document_segments": 0, "blobs": 1}
    run.extraction.recover()  # On restart.
    assert run.extraction.get(run_id)["status"] == "interrupted"
    multi_stub(run)
    run.extract()
    expect_part(run, 0, fx.EXP_MULTI[0])  # The end state equals SC-182 step 1.
    expect_part(run, 1, fx.EXP_MULTI[1])
    assert counts(run)["investment_accounts"] == 2 and counts(run)["document_segments"] == 2
    assert_ledger_healthy(run.store)


def test_multi_concurrent_two_extract_requests_in_a_row_are_one_run_and_two_statements(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-MULTI")
    multi_stub(run)
    config = ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning")
    first, created = run.extraction.enqueue(run.doc["id"], run.parse_id, config)
    second, again = run.extraction.enqueue(run.doc["id"], run.parse_id, config)  # The existing queue's dedupe.
    assert created and first == second and not again
    run.extraction.run(first, Work.detached())
    run.run = run.extraction.get(first)
    assert run.run["status"] == "succeeded", run.run["error"]
    expect_part(run, 0, fx.EXP_MULTI[0])
    expect_part(run, 1, fx.EXP_MULTI[1])
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM extraction_runs").fetchone()[0] == 1


def test_split_then_one_your_one_part_split_keeps_each_accounts_value_by_account_and_date_and_moves_nothing_between_them(pdf_store, local_model):
    run = multi(pdf_store, local_model)
    run.extract()
    expect_part(run, 1, fx.EXP_MULTI[1])
    with run.store.connection() as db:
        second = db.execute("SELECT id FROM investment_accounts WHERE account_key LIKE '%|2222|USD'").fetchone()[0]
        before = {name: [row for row in table_rows(db, name, ("updated_at", "extraction_run_id")) if row.get("account_id", row.get("id")) == second or name == "investment_accounts"]
                  for name in ("holdings", "investment_valuations")}
        before["investment_accounts"] = [row for row in table_rows(db, "investment_accounts", ("updated_at",)) if row["id"] == second]
    first_line = next(line.id for line in run.lines if line.text.strip())
    run.extraction.set_split(run.doc["id"], [first_line])  # PUT .../segments with one part.
    assert [(ordinal, source) for ordinal, _, _, _, source in segments_in(run)] == [(0, "user")]
    one_account_stub(run)
    run.extract(force=True)
    assert "segments" not in run.run["result"] and not [issue for issue in run.normalized["issues"] if issue.startswith(SPLIT_ISSUE_START)]  # Your choice: no issue.
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM investment_accounts").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM investment_valuations WHERE holding_id IS NULL AND as_of='2026-10-31'").fetchone()[0] == 2  # Each account keeps its value.
        after = {name: [row for row in table_rows(db, name, ("updated_at", "extraction_run_id")) if row.get("account_id", row.get("id")) == second or name == "investment_accounts"]
                 for name in ("holdings", "investment_valuations")}
        after["investment_accounts"] = [row for row in table_rows(db, "investment_accounts", ("updated_at",)) if row["id"] == second]
        assert after == before  # Account 2222's holdings, values and account are as they were: no value moved.
        assert db.execute("SELECT value_minor FROM investment_valuations WHERE account_id=? AND holding_id IS NULL", (second,)).fetchone()[0] == 525000
    assert_ledger_healthy(run.store)


def holding_of(store, tail, name):
    with store.connection() as db:
        return db.execute("SELECT h.id FROM holdings h JOIN investment_accounts a ON a.id=h.account_id WHERE a.account_key LIKE ? AND h.name=?", (f"%{tail}", name)).fetchone()


def holding_value(store, holding_id):
    with store.connection() as db:
        found = db.execute("SELECT value_minor FROM investment_valuations WHERE holding_id=? AND as_of='2026-10-31' AND source='statement'", (holding_id,)).fetchone()
    return found[0] if found else None


def account_issues(run, tail):
    with run.store.connection() as db:
        return json.loads(db.execute("SELECT v.validation_json FROM investment_valuations v JOIN investment_accounts a ON a.id=v.account_id "
                                     "WHERE a.account_key LIKE ? AND v.holding_id IS NULL AND v.as_of='2026-10-31'", (f"%{tail}",)).fetchone()[0])


def test_split_correction_a_correction_on_account_2222s_sysp_stays_on_it_after_extract_again_a_re_split_and_never_reaches_account_1111(pdf_store, local_model):
    run = multi(pdf_store, local_model)
    run.extract()
    sysp = holding_of(run.store, "|2222|USD", "SYNTH S&P 500 INDEX")[0]
    assert holding_of(run.store, "|1111|USD", "SYNTH S&P 500 INDEX") is None
    Investments(run.store).correct_holding(sysp, "value", "5000.00", as_of="2026-10-31")
    assert holding_value(run.store, sysp) == 500000
    with run.store.connection() as db:
        saved = [tuple(row) for row in db.execute("SELECT record_id,field,value,previous FROM record_corrections WHERE record_type='holding'")]
        first_values = [tuple(row) for row in db.execute("SELECT h.name,v.value_minor FROM investment_valuations v JOIN holdings h ON h.id=v.holding_id JOIN investment_accounts a "
                                                         "ON a.id=v.account_id WHERE a.account_key LIKE '%|1111|USD' ORDER BY h.name")]
    assert len(saved) == 1 and saved[0][0] == sysp

    def stays(as_one=False):
        assert holding_of(run.store, "|2222|USD", "SYNTH S&P 500 INDEX")[0] == sysp and holding_value(run.store, sysp) == 500000  # Still on 2222, still the correction.
        with run.store.connection() as db:
            assert [tuple(row) for row in db.execute("SELECT record_id,field,value,previous FROM record_corrections WHERE record_type='holding'")] == saved
            others = db.execute("SELECT v.value_minor FROM investment_valuations v JOIN holdings h ON h.id=v.holding_id JOIN investment_accounts a ON a.id=v.account_id "
                                "WHERE a.account_key LIKE '%|1111|USD' AND v.value_minor=500000").fetchall()
        assert others == []  # It never reaches account 1111.
        assert account_issues(run, "|2222|USD") == []
        issues = account_issues(run, "|1111|USD")
        assert not [issue for issue in issues if "Your change" in issue]  # No correction is held on 1111: it was never its own.
        if not as_one:  # A file read as one account: the values are not asserted (G12).
            assert issues == []

    # Extract again (the rule's split): the same holding, the same correction.
    multi_stub(run)
    run.extract(force=True)
    stays()
    with run.store.connection() as db:
        assert [tuple(row) for row in db.execute("SELECT h.name,v.value_minor FROM investment_valuations v JOIN holdings h ON h.id=v.holding_id JOIN investment_accounts a "
                                                 "ON a.id=v.account_id WHERE a.account_key LIKE '%|1111|USD' ORDER BY h.name")] == first_values
    # Re-split as one (your choice): account 2222 isn't read again, so its holding and correction stay; account 1111 reads SYSP as a holding of its own, a different one.
    run.extraction.set_split(run.doc["id"], [next(line.id for line in run.lines if line.text.strip())])
    one_account_stub(run)
    run.extract(force=True)
    stays(as_one=True)
    as_one = holding_of(run.store, "|1111|USD", "SYNTH S&P 500 INDEX")
    assert as_one is not None and as_one[0] != sysp and holding_value(run.store, as_one[0]) == 525000
    # Re-split by your split at page 3: each account is read on its own again; 2222 lists SYSP, so the correction applies to the same holding.
    run.extraction.set_split(run.doc["id"], [next(line.id for line in run.lines if line.id.startswith("page-3-") and line.text.strip())])
    multi_stub(run)
    run.extract(force=True)
    stays()
    assert holding_value(run.store, as_one[0]) is None  # Account 1111 no longer lists the holding it read as one: its value for the date goes, as for any reading.
    assert holding_of(run.store, "|2222|USD", "SYNTH S&P 500 INDEX")[0] == sysp
    assert_ledger_healthy(run.store)


# --- SL-07: SC-181 evidence, SC-176 step 5, the page's holdings and notes (FR-192, FR-188, FR-185, FR-186) -----------------------------------------------------------

def words_of(run):
    """Every printed word the reader saved, by id: its text and box (right edge = bbox[2])."""
    pages = run.service.get(run.parse_id)["result"]["pages"]
    return {word["id"]: word for page in pages for word in page["layout"]["words"]}


def sybx_of(run):
    with run.store.connection() as db:
        holding = db.execute("SELECT id FROM holdings WHERE name='SYNTH BOND INDEX FUND'").fetchone()[0]
        value = db.execute("SELECT id FROM investment_valuations WHERE holding_id=?", (holding,)).fetchone()[0]
    return holding, value


def wrapped(pdf_store, local_model):
    run = fixture(pdf_store, local_model, "IN-BROK-WRAP")
    run.stub([*fx.STUB_BROK[:2], ADMIRAL, *fx.STUB_BROK[2:]], ending="18,000.00")
    run.extract()
    return run


def test_sc181_step1_a_holdings_evidence_lists_its_lines_in_order_and_cites_each_printed_number(pdf_store, local_model):
    run = wrapped(pdf_store, local_model)
    holding, value_id = sybx_of(run)
    words, texts = words_of(run), {line.id: line.text for line in run.lines}
    with run.store.connection() as db:
        by_holding = provenance_for(db, "holding", holding)
        by_value = provenance_for(db, "investment_valuation", value_id, "value")
        cited = {name: provenance_for(db, "holding", holding, name)["provenance"]["document"] for name in ("value", "quantity", "price", "cost_basis")}
    assert by_holding["provenance"]["document"] == by_value["provenance"]["document"]  # The holding and its value row say the same.
    document = by_holding["provenance"]["document"]
    # y 480 (the row) then y 468 (its wrapped name), in order; the cited word is the value's.
    assert [texts[line_id].split(" | ")[0] for line_id in document["lines"]] == ["SYNTH BOND INDEX FUND", "ADMIRAL SHARES"]
    assert document["page"] == 1 and by_holding["provenance"]["kind"] == "extracted" and by_holding["provenance"]["model"]["run"] == run.run["id"]
    for name, text in (("value", "3,573.56"), ("quantity", "152.347"), ("price", "23.4567"), ("cost_basis", "3,600.00")):
        assert cited[name]["lines"] == document["lines"]
        [cell] = cited[name]["cells"]
        assert cell["quote"] == text and [words[word_id]["text"] for word_id in cell["word_ids"]] == [text], name
    assert words[cited["value"]["cells"][0]["word_ids"][0]]["bbox"][1] < 490 and words[cited["value"]["cells"][0]["word_ids"][0]]["bbox"][1] > 470  # y 480, not y 468's line.


def test_sc181_step2_the_ending_value_cites_its_anchor_word_never_the_year_to_date_one(pdf_store, local_model):
    run = wrapped(pdf_store, local_model)
    words = words_of(run)
    with run.store.connection() as db:
        found = provenance_for(db, "investment_valuation", run.run["publication"]["id"], "value")
        default = provenance_for(db, "investment_valuation", run.run["publication"]["id"])
    document = found["provenance"]["document"]
    assert default["provenance"]["document"] == document  # The account's value cites its ending value by default.
    [cell] = document["cells"]
    [word] = [words[word_id] for word_id in cell["word_ids"]]
    assert cell["quote"] == "18,000.00" and word["text"] == "18,000.00"
    assert round(word["bbox"][2]) == 440  # The This Period column's right edge (r 440), not Year to Date's r 540.
    assert [line for line in run.lines if line.id in document["lines"]][0].text.startswith("Ending Value")
    assert run.lines and document["lines"] == [cell["line_id"]]


def test_sc181_step2_a_split_files_second_account_cites_its_own_ending_value_and_holding(pdf_store, local_model):
    run = multi(pdf_store, local_model)
    run.extract()
    first, second = run.run["publication"]["segments"]
    assert first["account_id"] != second["account_id"]
    words = words_of(run)
    with run.store.connection() as db:
        ending = provenance_for(db, "investment_valuation", second["id"], "value")["provenance"]["document"]
        first_ending = provenance_for(db, "investment_valuation", first["id"], "value")["provenance"]["document"]
        sysp = db.execute("SELECT h.id FROM holdings h WHERE h.account_id=? AND h.name='SYNTH S&P 500 INDEX'", (second["account_id"],)).fetchone()[0]
        held = provenance_for(db, "holding", sysp)["provenance"]["document"]
        held_value = provenance_for(db, "holding", sysp, "value")["provenance"]["document"]
    assert [words[word_id]["text"] for word_id in ending["cells"][0]["word_ids"]] == ["5,250.00"]  # Never part 0's 18,000.00.
    assert [words[word_id]["text"] for word_id in first_ending["cells"][0]["word_ids"]] == ["18,000.00"]
    assert ending["page"] == 3 and first_ending["page"] == 2 and held["page"] == 3
    assert held_value["cells"][0]["quote"] == "5,250.00" and all(line_id.startswith("page-3-") for line_id in held["lines"])


def test_sc181_a_holding_with_no_reading_value_or_a_quote_has_no_evidence_to_find(pdf_store, local_model):
    run = wrapped(pdf_store, local_model)
    with run.store.connection() as db:
        db.execute("UPDATE investment_valuations SET extraction_run_id=NULL WHERE holding_id IS NOT NULL")
        holding, _ = sybx_of(run)
        found = provenance_for(db, "holding", holding)
    assert found["provenance"]["document"]["lines"] == [] and "cells" not in found["provenance"]["document"]


def test_sc176_step5_the_server_sends_the_printed_price_and_the_page_gets_the_holdings_and_notes(pdf_store, local_model):
    run = wrapped(pdf_store, local_model)
    account_id = run.account_id
    assert {view["identifier"]: view["price_text"] for view in Investments(run.store).get(account_id)["holdings"] if view["identifier"]} == {"SYMX": None, "SYBX": "23.4567",
                                                                                                                                     "SYGC": None}
    page = Investments(run.store).valuation(run.run["publication"]["id"])
    assert [(item["name"], item["value"]["display"], item["price_text"]) for item in page["holdings"]] == [
        ("SYNTH TOTAL MARKET ETF", "10,000.00 USD", None), ("SYNTH GROWTH CO", "3,002.50 USD", None), ("SYNTH BOND INDEX FUND", "3,573.56 USD", "23.4567"),
        ("Cash & Sweep", "1,423.94 USD", None)]  # In printed order, the server's money.
    assert page["notes"] == run.notes and any("ADMIRAL SHARES" in note for note in page["notes"])
    assert all(item["value_id"] and item["holding_id"] for item in page["holdings"])


def test_the_pages_holdings_and_notes_of_a_split_file_are_its_own_accounts(pdf_store, local_model):
    run = multi(pdf_store, local_model)
    run.extract()
    first, second = run.run["publication"]["segments"]
    one, two = (Investments(run.store).valuation(entry["id"]) for entry in (first, second))
    assert [item["name"] for item in two["holdings"]] == ["SYNTH S&P 500 INDEX"] and len(one["holdings"]) == 4
    assert two["notes"] == run.run["result"]["segments"][1]["normalized"]["notes"] and one["notes"] == run.run["result"]["segments"][0]["normalized"]["notes"]
