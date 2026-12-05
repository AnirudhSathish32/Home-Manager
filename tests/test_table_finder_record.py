"""Record without the printed grid (specs/pdf-table-engine-table-finder/test-contract.md), Record side.

This file holds SL-01's checks, the P-checks (`pcheck_*`), and SL-02's Record scenarios (SC-190 – SC-193, SC-197 and the failure variants): each new synthetic fixture has the shape the contract intends when the real reader reads it (the
reader is unchanged by this feature, FR-208, so a P-check that passes on the baseline commit passes after it), the lines its stubs cite are the stated
`{table.id}-row-{n}` lines or plain lines, and the committed characterization baseline holds the contract's premises (CH-1 – CH-4, CH-7; G16). SL-04 adds the API steps of SC-194 (the
run result's `engine_tables`) and the unit tests of `statement_tables.viewer_tables`. Later slices add the API steps of SC-195 here.

Expected values are the contract's, written out by hand in tests/table_finder_fixtures.py, never what the code produced. A failed P-check is a fixture or reader
problem (move the fixture's geometry), never a reason to change an expected value.
"""

from datetime import date
import hashlib
import json
from pathlib import Path

import pytest

import bill_engine_fixtures as bf
from conftest import assert_ledger_healthy
from home_manager.core.jobs import Work
from home_manager.documents import extraction, native_values
from home_manager.documents.extraction import ExtractionService
from home_manager.documents.layout_context import evidence_lines, native_page
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.finance import provenance, statement_tables
from home_manager.finance.investments import Investments
from home_manager.library import text_index
import investment_engine_fixtures as investment_fx
import paystub_engine_fixtures as paystub_fx
import pdf_import_fixtures as fx
import statement_account_fixtures as sf
import table_engine_fixtures as tf
import table_finder_fixtures as tff
from test_bill_engine_record import UTIL_FIELDS, UTIL_WRONG_AMOUNTS
from test_bill_engine_record import util as bill_util
from test_investment_engine_record import fixture as investment_fixture
from test_paystub_engine_record import swapped_stub_run
from test_pdf import pdf_store  # noqa: F401
from test_pdf_imports import env  # noqa: F401  The real API on a library the Filed helper records into.
from test_pdf_imports import no_network  # noqa: F401  C-net: autouse, nothing here connects to a non-loopback address.
from test_receipt_engine_record import online as receipt_online
from test_receipt_engine_record import online_stub
from test_statement_rebuild import s_replies, stored

BASELINE = Path(__file__).resolve().parent / "table_finder_data" / "baseline.json"


def read(tmp_path, name):
    """The fixture, read by the real reader with no model: every page is native text with a words-only footer (a page that needed the vision model would fail)."""
    result = fx.read_pdf(tmp_path, tff.FIXTURES[name]())
    assert [page.method for page in result.pages] == ["embedded_text"]
    assert fx.nonspace(result.pages[0].layout.raw_text) >= fx.MINIMUM_FOOTER
    assert native_page(result.pages[0]) is True
    return result


def lines_of(result):
    return dict(sf.reading_lines(result))


def cited(node, found=None):
    """Every (line id, quote) a stub's answers cite, in order."""
    found = [] if found is None else found
    if isinstance(node, dict):
        if set(node) == {"line_id", "quote"}:
            found.append((node["line_id"], node["quote"]))
        for child in node.values():
            cited(child, found)
    elif isinstance(node, list):
        for child in node:
            cited(child, found)
    return found


def assert_cites_printed_quotes(stub, lines):
    """Every citation names a line of the reading and quotes text that line prints (the citation check of Record would otherwise fail the run)."""
    found = cited(stub)
    assert found
    for line_id, quote in found:
        assert line_id in lines and quote in lines[line_id], (line_id, quote)


def trade_lines(stub):
    return [[item["line_id"] for item in trade["evidence"]] for trade in stub["TradeLines"][0]["trades"]]


# === P-checks: the shape of each fixture ====================================================================================

@pytest.mark.parametrize("name", ["CF-GRID", "CF-LABEL", "TX-1099", "LN-GRID"])
def test_pcheck_every_new_fixture_is_one_native_text_page_ending_with_the_words_only_footer(tmp_path, name):
    result = read(tmp_path, name)
    # The reader flags TX-1099's lot grid `unresolved_columns` (box 2a's row leaves three cells blank): a native page all the same (`read` asserts it), as the
    # earlier table-engine fixtures with blank cells are; no other layout issue is allowed on any fixture.
    allowed = {"unresolved_columns"} if name == "TX-1099" else set()
    assert len(result.pages) == 1 and set(fx.layout(result, 1).issues) == allowed and set(fx.page_issue_codes(result, 1)) <= ({"pdf_layout_review"} if allowed else set())
    assert fx.footer_text(result, 1) == tff.FOOTER and not any(character.isdigit() for character in tff.FOOTER)  # No amount in the footer.
    assert tff.PCHECKS[name](result) is fx.layout(result, 1)


def test_pcheck_sc190_cf_grid_has_one_printed_table_with_seven_headings_and_two_trade_rows_and_the_stub_cites_them(tmp_path):
    result = read(tmp_path, "CF-GRID")
    layout = tff.pcheck_cf_grid(result)
    [table] = layout.tables
    assert (table.id, table.rows, table.columns, table.header_rows) == ("page-1-layout-table-1", 3, 7, [0])
    lines = lines_of(result)
    assert [line_id for line_id in lines if tff.GRID_MARK in line_id] == ["page-1-layout-table-1-row-0", "page-1-layout-table-1-row-1", "page-1-layout-table-1-row-2"]
    assert lines["page-1-layout-table-1-row-1"] == "Buy | SYNTH TOTAL MARKET ETF | SYMX | 10 | 250.00 | 4.95 | 2,504.95"
    assert lines["page-1-layout-table-1-row-2"] == "Buy | SYNTH GROWTH CO | SYGC | 20 | 120.10 | 0.00 | 2,402.00"
    stub = tff.stub_cf_grid(sf.reading_lines(result))
    assert trade_lines(stub) == [[line_id] for line_id in tff.EXP_CF_GRID_LINES]  # Each trade cites its grid row's line.
    assert_cites_printed_quotes(stub, lines)
    assert tff.stub_cf_grid(sf.reading_lines(result), amount_1="2,540.95")["TradeLines"][0]["trades"][0]["amount"] == "2,540.95"  # Variant (c): not printed in its line.
    assert "2,540.95" not in lines[tff.EXP_CF_GRID_LINES[0]]


def test_pcheck_sc190_cf_label_has_no_printed_table_and_the_stub_cites_its_labelled_lines(tmp_path):
    result = read(tmp_path, "CF-LABEL")
    assert tff.pcheck_cf_label(result).tables == []
    lines = lines_of(result)
    assert not [line_id for line_id in lines if tff.GRID_MARK in line_id]  # Every line is a plain line.
    [(_, first)] = [pair for pair in lines.items() if pair[1].startswith("Security: ")]
    assert first == "Security: SYNTH TOTAL MARKET ETF (SYMX)"
    stub = tff.stub_cf_label(sf.reading_lines(result))
    [cited_lines] = trade_lines(stub)
    assert [lines[line_id] for line_id in cited_lines] == ["Security: SYNTH TOTAL MARKET ETF (SYMX)", "Quantity: 10", "Price: 250.00", "Fees: 4.95", "Net Amount: 2,504.95"]
    assert_cites_printed_quotes(stub, lines)


def test_pcheck_sc191_tx_1099_has_one_lot_grid_whose_last_row_is_box_2a_and_the_div_boxes_are_plain_lines(tmp_path):
    result = read(tmp_path, "TX-1099")
    layout = tff.pcheck_tx_1099(result)
    [table] = layout.tables
    assert (table.id, table.rows, table.columns, table.header_rows) == ("page-1-layout-table-1", 4, 5, [0])
    lines = lines_of(result)
    assert [line_id for line_id in lines if tff.GRID_MARK in line_id] == [f"page-1-layout-table-1-row-{number}" for number in range(4)]
    assert lines["page-1-layout-table-1-row-3"].startswith("Box 2a Total capital gain distr.") and lines["page-1-layout-table-1-row-3"].endswith("85.25")
    plain = {text: line_id for line_id, text in lines.items() if tff.GRID_MARK not in line_id}
    assert "Box 1a Total ordinary dividends 412.50" in plain and "Box 1b Qualified dividends 300.00" in plain  # The DIV boxes are plain lines.
    stub = tff.stub_tx(sf.reading_lines(result))
    boxes = stub["TaxBoxes"][0]["boxes"]
    assert [(box["form"], box["box"], box["amount"], [item["line_id"] for item in box["evidence"]]) for box in boxes] == [
        ("1099-DIV", "1a", "412.50", [plain["Box 1a Total ordinary dividends 412.50"]]), ("1099-DIV", "1b", "300.00", [plain["Box 1b Qualified dividends 300.00"]]),
        ("1099-DIV", "2a", "85.25", ["page-1-layout-table-1-row-3"]), ("1099-DIV", "1a", "412.50", [plain["Box 1a Total ordinary dividends 412.50"]])]  # A repeated 1a.
    assert_cites_printed_quotes(stub, lines)


def test_pcheck_sc193_ln_grid_has_one_balance_table_and_the_stub_cites_both_values_on_its_second_row(tmp_path):
    result = read(tmp_path, "LN-GRID")
    layout = tff.pcheck_ln_grid(result)
    [table] = layout.tables
    assert (table.id, table.rows, table.columns, table.header_rows) == ("page-1-layout-table-1", 3, 6, [0])
    lines = lines_of(result)
    assert lines["page-1-layout-table-1-row-2"] == "10/01/2026 | Monthly payment | 1,850.00 | 414.40 | 1,435.60 | 280,831.20"
    stub = tff.stub_ln(sf.reading_lines(result))
    summary = stub["LoanDocumentSummary"][0]
    assert [item["line_id"] for field in ("principal_balance", "monthly_payment") for item in summary[field]["evidence"]] == ["page-1-layout-table-1-row-2"] * 2
    assert summary["interest_rate"]["evidence"][0]["line_id"] in lines and tff.GRID_MARK not in summary["interest_rate"]["evidence"][0]["line_id"]
    assert_cites_printed_quotes(stub, lines)


@pytest.mark.parametrize("which", ["RIGHT", "BAL", "DIR"])
def test_pcheck_sc192_st_fault_is_the_headed_withdrawals_deposits_balance_page_and_each_stub_cites_its_rows(tmp_path, which):
    result = read(tmp_path, "ST-FAULT")
    layout = tff.pcheck_st_fault(result)
    [grid] = fx.native_transactions_tables(result, 1)
    assert grid[0] == list(sf.HEADING5) and len(grid) == 4 and len(layout.tables) == 1  # One printed table: HEADING5 in row 0 and three body rows.
    lines = lines_of(result)
    stub = tff.stub_w(sf.reading_lines(result), which)
    rows = stub["Transactions"][0]["transactions"]
    assert [row["evidence"][0]["line_id"] for row in rows] == [f"page-1-layout-table-1-row-{number}" for number in (1, 2, 3)]
    expected = {"RIGHT": [("1,200.00", "debit"), ("2,500.00", "credit"), ("150.00", "credit")],  # 1,000.00 - 1,200.00 + 2,500.00 + 150.00 = 2,450.00
                "BAL": [("200.00", "debit"), ("2,300.00", "credit"), ("2,450.00", "credit")],  # 1,000.00 - 200.00 + 2,300.00 + 2,450.00 = 5,550.00
                "DIR": [("1,200.00", "debit"), ("2,500.00", "credit"), ("150.00", "debit")]}  # 1,000.00 - 1,200.00 + 2,500.00 - 150.00 = 2,150.00
    assert [(row["amount"], row["direction"]) for row in rows] == expected[which]
    for row in rows:  # Each amount is printed in the row it cites (the Balance cell for BAL).
        assert row["amount"] in lines[row["evidence"][0]["line_id"]]
    assert_cites_printed_quotes(stub, lines)


def test_pcheck_the_hand_worked_arithmetic_of_the_contracts_fixtures():
    assert 10 * 25000 + 495 == tff.EXP_CF_GRID_TRADES[0][-1] == 250495 and 20 * 12010 + 0 == tff.EXP_CF_GRID_TRADES[1][-1] == 240200
    assert 310000 - 250000 == 60000 and 180000 - 195000 == -15000  # The 1099-B lots' gains, in minor units: 600.00 and -150.00.
    assert (41250, 30000, 8525) == tuple(box[3] for box in tff.EXP_TX_BOXES)
    assert 100000 - 120000 + 250000 + 15000 == 245000  # STUB-W-RIGHT reconciles with the closing balance 2,450.00.
    assert 100000 - 20000 + 230000 + 245000 == 555000 != 245000  # STUB-W-BAL: 5,550.00.
    assert 100000 - 120000 + 250000 - 15000 == 215000 != 245000  # STUB-W-DIR: 2,150.00.
    assert 41230 + 143770 == 185000 and 41440 + 143560 == 185000 and 28124560 - 41440 == 28083120 == tff.EXP_LN["value_minor"]
    assert tff.EXP_LN["monthly_payment_minor"] == 185000


def test_pcheck_the_committed_baseline_records_the_contracts_premises():
    """tests/table_finder_data/baseline.json was written on START_HEAD by tests/table_finder_baseline.py (which exits 1 and writes nothing when a premise fails): CH-1 –
    CH-4 and CH-7 hold in it, and G16 (CF-LABEL's `cross_checks`) is recorded."""
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    grid, label = baseline["ch1"]["CF-GRID"], baseline["ch1"]["CF-LABEL"]
    assert grid["publication"] == {"reason": tff.TODAY_CF_GRID_REASON, "status": "blocked"}  # CH-1: no trade is recorded for CF-GRID today.
    assert tff.TODAY_CF_GRID_NOTE in grid["result"]["normalized"]["issues"]
    assert [trade["amount_minor"] for trade in label["result"]["normalized"]["trades"]] == [tff.TODAY_CF_LABEL_AMOUNT]  # CF-LABEL records one trade of 250495.
    assert baseline["ch1"]["g16_cf_label_cross_checks"] == label["result"]["normalized"]["cross_checks"] == 1  # G16: one trade whose quantity x price + fees holds.
    boxes = baseline["ch2"]["TX-1099"]["result"]["normalized"]["boxes"]
    assert [(box["form"], box["box"], box["amount_minor"]) for box in boxes] == tff.TODAY_TX_BOXES  # CH-2: 2a is left out today; 1a and 1b are recorded.
    assert tff.TODAY_CF_GRID_NOTE in baseline["ch2"]["TX-1099"]["result"]["normalized"]["issues"]
    assert [amount for _, amount, _ in baseline["ch3"]["ST-FAULT-BAL"]["transactions"]] == tff.TODAY_W_BAL_AMOUNTS  # CH-3: anchored to Withdrawals / Deposits today.
    assert tff.TODAY_LN_NOTE in baseline["ch4"]["LN-GRID"]["result"]["normalized"]["issues"]  # CH-4.
    cells = [cell for link in baseline["ch5"]["named"]["S"]["evidence_links"] if link["record_type"] == "transaction" for cell in link["locator"]["cell_ids"]]
    assert cells and all(cell.startswith("page-1-layout-table-1-row-") for cell in cells)  # CH-7: S's transaction locators name grid cells.
    assert set(baseline["ch7"]) == {"S", "RC-ONLINE"} and all(words for entry in baseline["ch7"].values() for words in entry["ids"].values())


# === Record: no printed grid reaches a model or decides a value (SL-02) ====================================================================================

OLD_VERSION = "typed-extraction-v60-investment-engine"
ANCHOR_NOTES = ("has no unambiguous native source column; check the row.", "has no unambiguous native source cell; check its column.",
                "A statement amount has no debit/credit column; check its direction.", "A row cites several native table rows; its column associations need review.",
                "A table row with an unresolved required amount was left out of the ledger; review the source.",
                "Several extracted records cite the same native table row", "native table row(s) were not accounted for")


class Filed:
    """One fixture captured and read by the real reader (its P-check done), ready to Extract with a stub; every run's requests and result are kept."""

    def __init__(self, pdf_store, local_model, name, pages=None):
        self.name, self.model, self.store = name, local_model, pdf_store[1]
        self.recorded, self.reading = stored(pdf_store, local_model, pages or tff.FIXTURES[name]())
        tff.PCHECKS[name](self.reading)
        self.service, self.doc, self.parse_id, self.lines = self.recorded.service, self.recorded.doc, self.recorded.parse_id, self.recorded.lines
        self.runs, self.spied = [], []
        self.files = self.snapshot()

    def snapshot(self):
        """C-docs: the sha256 of every original and every file of every reading folder."""
        root = self.store.library.inbox.parents[1]
        return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                for folder in ("Library", "extracted", "originals") for path in sorted((root / folder).rglob("*")) if path.is_file()}

    def extract(self, replies=None, force=False, **stubs):
        """Extract with `replies` (a function of the reading's lines, or the dict `by_schema` takes): (the run, the requests it made)."""
        replies = replies or self.stub
        self.model["by_schema"] = replies(self.lines) if callable(replies) else replies
        before = len(self.model["requests"])
        config = ReasoningConfig(base_url=self.model["config"].base_url, model="synthetic-reasoning")
        service = ExtractionService(self.store, self.service)
        run_id, _ = service.enqueue(self.doc["id"], self.parse_id, config, force=force, home_currency="USD")
        service.run(run_id, Work.detached())
        run, requests = service.get(run_id), self.model["requests"][before:]
        self.runs.append((run, requests))
        return run, requests

    @property
    def stub(self):
        return {"CF-GRID": tff.stub_cf_grid, "CF-LABEL": tff.stub_cf_label, "TX-1099": tff.stub_tx, "LN-GRID": tff.stub_ln, "ST-FAULT": tff.stub_w}[self.name]

    def succeeded(self, *args, **options):
        run, requests = self.extract(*args, **options)
        assert run["status"] == "succeeded", run["error"]
        return run, requests

    def check_untouched(self):
        assert self.snapshot() == self.files  # C-docs: no saved reading is rewritten (FR-208).
        assert_ledger_healthy(self.store)  # C-ledger


@pytest.fixture
def spies(monkeypatch):
    """C-no-anchor's spies: the tables each call of `anchor_rows` / `anchor_summary` receives (none is expected to be called at all)."""
    received = []
    for name in ("anchor_rows", "anchor_summary"):
        original = getattr(native_values, name)

        def spy(*args, _original=original, **options):
            received.extend(args[1] if _original.__name__ == "anchor_summary" else args[2])
            return _original(*args, **options)
        monkeypatch.setattr(native_values, name, spy)
    return received


def requests_of(requests):
    return [(request["response_format"]["json_schema"]["name"], json.loads(request["messages"][1]["content"]), json.dumps(request["messages"])) for request in requests]


def assert_no_grid(requests, new_fixture=True):
    """C-no-grid: no request (Classification included) carries a `-layout-table-` table; on a fixture with no engine or vision table, no `reported_tables` and no headings sentence."""
    assert requests
    for schema, content, whole in requests_of(requests):
        assert not [table for table in content.get("reported_tables") or [] if tff.GRID_MARK in str(table.get("table_id"))], schema
        if new_fixture:
            assert not content.get("reported_tables") and tff.HEADINGS_SENTENCE not in whole, schema


def assert_no_anchor(run, spies):
    """C-no-anchor: nothing anchored on a printed table, and no anchoring note anywhere in the run's result."""
    assert not [table for table in spies if getattr(table, "source", None) == "pdf_text" or tff.GRID_MARK in str(getattr(table, "id", ""))]
    whole = json.dumps(run["result"])
    assert not [note for note in ANCHOR_NOTES if note in whole], [note for note in ANCHOR_NOTES if note in whole]


def assert_cited(run, filed):
    """C-cited: every citation of the run's header and rows quotes text its line prints, and none carries a reference with `source: "pdf_text"` (anchoring's)."""
    lines = dict(filed.lines)
    for node in (run["result"]["header"], run["result"]["rows"]):
        for line_id, quote in cited(json.loads(json.dumps(node, default=str))):
            assert line_id in lines and " ".join(quote.replace(" | ", " ").split()) in " ".join(lines[line_id].replace(" | ", " ").split()), (line_id, quote)
    assert '"source": "pdf_text"' not in json.dumps(run["result"])
    assert not run["result"].get("cell_references") and not run["result"].get("summary_cell_evidence")


def run_checks(filed, run, requests, spies, new_fixture=True):
    assert_no_grid(requests, new_fixture)
    assert_no_anchor(run, spies)
    assert_cited(run, filed)
    filed.check_untouched()


def trades_of(run):
    return [(t["action"], t["name"], t["identifier"], t["instrument_class"], t["quantity"], t["price_minor"], t["fees_minor"], t["amount_minor"])
            for t in run["result"]["normalized"]["trades"]]


# --- SC-190: a confirmation's trades read from their lines ---------------------------------------------------------------------------------------------

def test_sc190_a_confirmations_grid_rows_are_read_from_their_lines_not_from_the_printed_grid(pdf_store, local_model, spies):
    filed = Filed(pdf_store, local_model, "CF-GRID")
    run, requests = filed.succeeded()
    assert (run["publication"]["record_type"], run["publication"]["trades"], run["publication"]["review_status"]) == ("investment_confirmation", 2, "proposed")
    normalized = run["result"]["normalized"]
    assert trades_of(run) == tff.EXP_CF_GRID_TRADES and [t["locator"]["line_ids"] for t in normalized["trades"]] == [[line] for line in tff.EXP_CF_GRID_LINES]
    assert normalized["cross_checks"] == tff.EXP_CF_CROSS_CHECKS  # 10 x 25000 + 495 = 250495; 20 x 12010 + 0 = 240200 (G16).
    assert not [issue for issue in normalized["issues"] if issue.startswith(("Trade 1 (", "Trade 2 ("))]
    assert "No trade or purchase was read from the confirmation." not in normalized["issues"]
    run_checks(filed, run, requests, spies)
    account = Investments(filed.store, date(2026, 11, 30)).get(run["publication"]["account_id"])
    # An equity or fund buy has no term to value, so it adds no holding row today (the treasury confirmations' tests assert holdings); the confirmation holds both trades, proposed.
    [confirmation] = account["confirmations"]
    assert confirmation["review_status"] == "proposed" and [trade["amount"]["minor"] for trade in confirmation["trades"]] == [250495, 240200] and account["current"] is None


def test_sc190_variant_b_the_labelled_confirmation_is_read_as_it_always_was(pdf_store, local_model, spies):
    filed = Filed(pdf_store, local_model, "CF-LABEL")
    run, requests = filed.succeeded()
    assert run["publication"]["trades"] == 1 and run["publication"]["review_status"] == "proposed"
    assert trades_of(run) == tff.EXP_CF_GRID_TRADES[:1] and run["result"]["normalized"]["cross_checks"] == 1
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))["ch1"]["CF-LABEL"]["result"]["normalized"]  # No grid, so nothing changes (CH-1).
    assert {key: run["result"]["normalized"][key] for key in ("trades", "issues", "cross_checks")} == {key: baseline[key] for key in ("trades", "issues", "cross_checks")}
    assert run["result"]["notes"] == json.loads(BASELINE.read_text(encoding="utf-8"))["ch1"]["CF-LABEL"]["result"]["notes"]
    run_checks(filed, run, requests, spies)


def test_sc190_variant_c_an_amount_not_printed_in_its_line_is_retried_then_fails_the_run_and_the_grids_cell_never_replaces_it(pdf_store, local_model, spies):
    filed = Filed(pdf_store, local_model, "CF-GRID")
    wrong = lambda lines: {**tff.stub_cf_grid(lines), "TradeLines": [tff.stub_cf_grid(lines, amount_1="2,540.95")["TradeLines"][0] for _ in range(8)]}
    run, requests = filed.extract(wrong)
    assert run["status"] == "failed" and "trades.0: the amount is not printed in its cited evidence" in run["error"]  # Trade 1's amount.
    assert len([schema for schema, _, _ in requests_of(requests) if schema == "TradeLines"]) > 1  # Today's citation check retried.
    with filed.store.connection() as db:
        assert db.execute("SELECT count(*) FROM investment_confirmations").fetchone()[0] == 0
    assert_no_grid(requests)
    assert not [table for table in spies if getattr(table, "source", None) == "pdf_text"]
    filed.check_untouched()


# --- SC-191: a consolidated 1099's boxes ---------------------------------------------------------------------------------------------------------------

def test_sc191_a_box_cited_on_a_grid_row_with_no_amount_heading_is_recorded_and_a_repeated_box_counts_once(pdf_store, local_model, spies):
    filed = Filed(pdf_store, local_model, "TX-1099")
    run, requests = filed.succeeded()
    assert (run["document_type"], run["publication"]["record_type"], run["publication"]["review_status"]) == ("investment_tax_form", "tax_form", "proposed")
    normalized = run["result"]["normalized"]
    assert normalized["tax_year"] == 2026
    assert [(box["form"], box["box"], box["label"], box["amount_minor"]) for box in normalized["boxes"]] == tff.EXP_TX_BOXES
    assert not [issue for issue in normalized["issues"] if "was not recorded" in issue]
    run_checks(filed, run, requests, spies)
    # Step 4's box 2a: its saved locator names the grid row's line (its quote the row's text) ...
    [box] = [box for box in normalized["boxes"] if box["box"] == "2a"]
    assert box["locator"]["line_ids"] == ["page-1-layout-table-1-row-3"] and box["locator"]["quotes"][0].startswith("Box 2a Total capital gain distr.")


def test_sc191_step_4_the_api_answers_box_2a_from_the_boxs_saved_locator(env, local_model, spies):
    filed = Filed((env.store.library.inbox, env.store), local_model, "TX-1099")
    run, _ = filed.succeeded()
    form_id = run["publication"]["id"]
    [box] = [box for box in run["result"]["normalized"]["boxes"] if box["box"] == "2a"]
    for field in ("2a", "1099-DIV box 2a"):
        response = env.client.get(f"/api/provenance/tax_form/{form_id}", params={"field": field})
        assert response.status_code == 200, response.text
        found = response.json()["provenance"]
        assert found["kind"] == "extracted" and found["model"]["run"] == run["id"]
        assert found["document"] == {"id": filed.doc["id"], "page": 1, "lines": ["page-1-layout-table-1-row-3"], "quote": box["locator"]["quotes"][0]}
        assert dict(filed.lines)["page-1-layout-table-1-row-3"].replace(" | ", " ").split() == found["document"]["quote"].replace(" | ", " ").split()  # The row's text.
    one_a = env.client.get(f"/api/provenance/tax_form/{form_id}", params={"field": "1a"}).json()["provenance"]["document"]
    assert one_a["lines"] and one_a["lines"] != ["page-1-layout-table-1-row-3"]  # Each box cites its own saved lines.
    header = env.client.get(f"/api/provenance/tax_form/{form_id}", params={"field": "payer"})  # Not a box: read from the run's header as before.
    assert header.status_code == 200 and header.json()["provenance"]["document"]["id"] == filed.doc["id"]


# --- SC-192: a statement page the engine didn't read ---------------------------------------------------------------------------------------------------

@pytest.fixture
def engine_fault(monkeypatch):
    def raising(*args, **options):
        raise RuntimeError("injected engine fault")
    monkeypatch.setattr(statement_tables, "engine_pages", raising)
    monkeypatch.setattr(statement_tables, "read", raising)


def statement_of(filed, run):
    with filed.store.connection() as db:
        return [(row["posted_date"], row["amount_minor"], row["description_raw"]) for row in db.execute(
            "SELECT posted_date,amount_minor,description_raw FROM transactions WHERE statement_id=? ORDER BY id", (run["publication"]["id"],))]


def statement_record(filed, run):
    from home_manager.finance.ledger import Ledger
    return Ledger(filed.store).record("statement", run["publication"]["id"])


@pytest.mark.parametrize("which, expected, reconciles", [("RIGHT", tff.EXP_W_RIGHT, True), ("BAL", tff.EXP_W_BAL, False), ("DIR", tff.EXP_W_DIR, False)])
def test_sc192_a_statement_page_the_engine_didnt_read_keeps_the_models_rows_directions_and_amounts(pdf_store, local_model, engine_fault, spies, which, expected, reconciles):
    filed = Filed(pdf_store, local_model, "ST-FAULT")
    run, requests = filed.succeeded(lambda lines: tff.stub_w(lines, which))
    assert statement_of(filed, run) == expected  # The model's amounts and directions stand: three transactions every time.
    record = statement_record(filed, run)
    issues = record["issues"]
    assert (issues + (record.get("details") or {}).get("notes", [])).count(extraction.REBUILD_FAILED) == 1
    arithmetic = [issue for issue in issues if issue.startswith("Statement arithmetic does not reconcile")]
    assert bool(arithmetic) is (not reconciles) and record["review_status"] == "needs_review"  # The fallback's own issue also asks for review.
    if which == "BAL":
        assert "5,550.00 USD" in arithmetic[0]  # 1,000.00 - 200.00 + 2,300.00 + 2,450.00
    if which == "DIR":
        assert "2,150.00 USD" in arithmetic[0]  # 1,000.00 - 1,200.00 + 2,500.00 - 150.00
    run_checks(filed, run, requests, spies, new_fixture=False)  # ST-FAULT's requests carry no printed grid; the engine failed, so they hold no engine table either.
    with filed.store.connection() as db:
        assert db.execute("SELECT count(*) FROM financial_evidence_links WHERE locator_json LIKE '%\"rebuilt\": true%'").fetchone()[0] == 0


def test_sc192_the_missed_row_pass_places_the_row_the_model_gave_with_its_own_amount(pdf_store, local_model, engine_fault, spies):
    filed = Filed(pdf_store, local_model, "ST-FAULT")

    def replies(lines):
        stub = tff.stub_w(lines, "RIGHT")
        third = stub["Transactions"][0]["transactions"][2]
        stub["Transactions"] = [{"transactions": stub["Transactions"][0]["transactions"][:2]}, {"transactions": [{**third, "amount": "2,450.00", "evidence": third["evidence"]}]}]
        return stub

    run, requests = filed.succeeded(replies)
    assert len([schema for schema, _, _ in requests_of(requests) if schema == "Transactions"]) == 2  # Premise: the missed-row pass asked once more.
    assert statement_of(filed, run)[2][:2] == ("2026-08-20", 245000)  # The model's, printed in the line it cites.
    assert_no_anchor(run, spies)
    filed.check_untouched()


# --- SC-193: a loan statement's header ----------------------------------------------------------------------------------------------------------------

def test_sc193_a_loan_headers_values_are_the_models_cited_values_not_cells_of_the_grid(pdf_store, local_model, spies):
    filed = Filed(pdf_store, local_model, "LN-GRID")
    run, requests = filed.succeeded()
    assert run["publication"]["review_status"] == "proposed"
    normalized = run["result"]["normalized"]
    assert {key: normalized[key] for key in tff.EXP_LN} == tff.EXP_LN
    for name, quote in (("principal_balance", "280,831.20"), ("monthly_payment", "1,850.00")):  # The stub's citation stands: the y 668 row's line with the stub's quote, not a cell.
        assert [(cite["line_id"], cite["quote"]) for cite in run["result"]["header"][name]["evidence"]] == [("page-1-layout-table-1-row-2", quote)]
    assert "has no unambiguous native source cell" not in json.dumps(run["result"])
    run_checks(filed, run, requests, spies)


# --- SC-197: the version and existing records ---------------------------------------------------------------------------------------------------------

def test_sc197_the_version_changed_a_reviewed_confirmation_is_kept_and_extract_again_is_stable(pdf_store, local_model, monkeypatch, tmp_path):
    assert extraction.EXTRACTION_VERSION not in (OLD_VERSION, "") and extraction.EXTRACTION_VERSION == "typed-extraction-v61-no-printed-grid"
    filed = Filed(pdf_store, local_model, "CF-GRID")
    with monkeypatch.context() as patch:
        patch.setattr(extraction, "EXTRACTION_VERSION", OLD_VERSION)  # The new code's reading under the old label (G14).
        first, _ = filed.succeeded()
    assert first["publication"]["status"] == "published"
    again, requests = filed.succeeded(force=True)
    assert again["publication"]["id"] == first["publication"]["id"] and again["publication"]["account_id"] == first["publication"]["account_id"]
    assert trades_of(again) == tff.EXP_CF_GRID_TRADES
    assert_no_grid(requests)

    def rows():
        with filed.store.connection() as db:
            return {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
                    for table in ("investment_confirmations", "investment_events", "holdings", "financial_evidence_links")}

    def stable(tables):
        return {name: [{key: value for key, value in row.items() if key not in ("created_at", "updated_at", "extraction_run_id", "run_id")} for row in found] for name, found in tables.items()}
    after_first = rows()
    assert len(after_first["investment_confirmations"]) == 1
    second, second_requests = filed.succeeded(force=True)
    assert stable(rows()) == stable(after_first)
    assert (second["result"]["normalized"], second["result"]["notes"]) == (again["result"]["normalized"], again["result"]["notes"])
    assert [(schema, json.dumps(content, sort_keys=True)) for schema, content, _ in requests_of(second_requests)] == \
           [(schema, json.dumps(content, sort_keys=True)) for schema, content, _ in requests_of(requests)]  # FR-211: the same schemas, count and payloads.
    assert_no_grid(second_requests)


def test_sc197_a_verified_confirmation_read_by_the_previous_version_is_kept_as_reviewed(pdf_store, local_model, monkeypatch):
    filed = Filed(pdf_store, local_model, "CF-LABEL")
    with monkeypatch.context() as patch:
        patch.setattr(extraction, "EXTRACTION_VERSION", OLD_VERSION)
        first, _ = filed.succeeded()
    Investments(filed.store, date(2026, 11, 30)).review_confirmation(first["publication"]["id"], "verified")

    def rows():
        with filed.store.connection() as db:
            return {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")] for table in ("investment_confirmations", "investment_events", "holdings")}
    before = rows()
    again, requests = filed.succeeded(force=True)
    assert again["publication"]["status"] == "kept_reviewed" and rows() == before
    assert_no_grid(requests)


def test_sc197_no_migration_is_added():
    names = sorted(path.name for path in (Path(__file__).resolve().parent.parent / "src" / "home_manager" / "library" / "migrations").glob("*") if path.is_file())
    assert names and not [name for name in names if "table_finder" in name or "printed_grid" in name]


# --- Failure, retry, duplicate and restart variants -----------------------------------------------------------------------------------------------------

def test_retry_after_a_failed_run_publishes_nothing_then_extract_again_gives_sc190s_end_state(pdf_store, local_model, spies):
    filed = Filed(pdf_store, local_model, "CF-GRID")
    broken = lambda lines: {**tff.stub_cf_grid(lines), "TradeLines": []}  # The reply is missing: the model server falls back to its default answer, which is no trade list.
    failed, _ = filed.extract(broken)
    assert failed["status"] == "failed"
    with filed.store.connection() as db:
        assert db.execute("SELECT count(*) FROM investment_confirmations").fetchone()[0] == 0
    run, requests = filed.succeeded(force=True)
    assert trades_of(run) == tff.EXP_CF_GRID_TRADES and run["publication"]["trades"] == 2
    with filed.store.connection() as db:
        assert db.execute("SELECT count(*) FROM investment_confirmations").fetchone()[0] == 1
    run_checks(filed, run, requests, spies)


def test_duplicate_capture_of_cf_grid_is_one_file_and_one_confirmation(pdf_store, local_model, spies):
    from conftest import inbox_scan
    from test_pdf import make_pdf
    filed = Filed(pdf_store, local_model, "CF-GRID")
    run, requests = filed.succeeded()
    make_pdf(pdf_store[0] / "copy.pdf", tff.cf_grid_pages())
    assert filed.store.job(inbox_scan(filed.store))["counts"] == {"duplicate": 1, "unchanged": 1}  # The second copy has the same bytes: a duplicate link, as today.
    again, _ = filed.succeeded(force=True)
    with filed.store.connection() as db:
        assert db.execute("SELECT count(*) FROM blobs").fetchone()[0] == 1 and db.execute("SELECT count(*) FROM investment_confirmations").fetchone()[0] == 1
    assert again["publication"]["id"] == run["publication"]["id"]


def test_restart_after_reading_and_before_publishing_ends_in_sc191s_state(pdf_store, local_model, monkeypatch, spies):
    filed = Filed(pdf_store, local_model, "TX-1099")
    filed.model["by_schema"] = tff.stub_tx(filed.lines)
    config = ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning")
    service = ExtractionService(filed.store, filed.service)
    run_id, _ = service.enqueue(filed.doc["id"], filed.parse_id, config, home_currency="USD")

    def stopped(*args, **kwargs):
        raise KeyboardInterrupt  # The process stops: nothing catches it, so the run stays "running".
    with monkeypatch.context() as patch:
        patch.setattr(ExtractionService, "record", stopped)
        with pytest.raises(KeyboardInterrupt):
            service.run(run_id, Work.detached())
    assert service.get(run_id)["status"] == "running"
    service.recover()  # On restart.
    assert service.get(run_id)["status"] == "interrupted"
    run, requests = filed.succeeded(force=True)
    assert [(box["form"], box["box"], box["label"], box["amount_minor"]) for box in run["result"]["normalized"]["boxes"]] == tff.EXP_TX_BOXES
    run_checks(filed, run, requests, spies)


def test_recovery_after_an_engine_fault_the_next_extract_reads_the_page_with_the_engine(pdf_store, local_model, monkeypatch, spies):
    filed = Filed(pdf_store, local_model, "ST-FAULT")
    with monkeypatch.context() as patch:
        def raising(*args, **options):
            raise RuntimeError("injected engine fault")
        patch.setattr(statement_tables, "engine_pages", raising)
        patch.setattr(statement_tables, "read", raising)
        faulted, _ = filed.succeeded(lambda lines: tff.stub_w(lines, "RIGHT"))
    assert [issue for issue in statement_record(filed, faulted)["issues"]].count(extraction.REBUILD_FAILED) == 1
    recovered, requests = filed.succeeded(lambda lines: tff.stub_w(lines, "RIGHT"), force=True)
    assert statement_of(filed, recovered) == tff.EXP_W_RIGHT and extraction.REBUILD_FAILED not in statement_record(filed, recovered)["issues"]
    with filed.store.connection() as db:
        assert db.execute("SELECT count(*) FROM statements").fetchone()[0] == 1  # No duplicate statement.
    assert_no_grid(requests, new_fixture=False)


# --- SC-194 (API steps): the run result's `engine_tables` ---------------------------------------------------------------------------------------------

TABLE_KEYS = {"id", "page", "roles", "header_rows", "rows", "guesses"}


def request_tables(run):
    """Per table id, the header rows and rows (row id -> cell texts) the run's rows requests (not the classification or the summary) sent: the engines' own tables."""
    found = {}
    for request in run.local_model["requests"][run.before:]:
        schema = request["response_format"]["json_schema"]["name"]
        if schema == "Classification" or schema.endswith("Summary"):
            continue
        for table in json.loads(request["messages"][1]["content"]).get("reported_tables", []):
            entry = found.setdefault(table["table_id"], {"header": {}, "rows": {}})
            entry["header"].update({row["row_id"]: [cell["text"] for cell in row["cells"]] for row in table["header_rows"]})
            entry["rows"].update({row["row_id"]: [cell["text"] for cell in row["cells"]] for row in table["rows"]})
    return found


def shown_tables(tables):
    """The same shape from `engine_tables` (rows of one table on several pages joined)."""
    found = {}
    for table in tables:
        assert set(table) == TABLE_KEYS and table["page"] == 1
        entry = found.setdefault(table["id"], {"header": {}, "rows": {}})
        entry["header"].update({row["id"]: [cell["quote"] for cell in row["cells"]] for row in table["header_rows"]})
        entry["rows"].update({row["id"]: [cell["quote"] for cell in row["cells"]] for row in table["rows"]})
    return found


def assert_cells_are_words(tables, evidence):
    """Every non-blank cell names words of its page that print its quote, and a line id."""
    words = {word.id: word.text for page in evidence.pages for word in page.layout.words}
    for table in tables:
        for row in [*table["header_rows"], *table["rows"]]:
            assert set(row) == {"id", "line_id", "total", "cells"}
            for cell in row["cells"]:
                assert set(cell) == {"id", "quote", "word_ids", "line_id"}
                if cell["word_ids"]:
                    assert " ".join(words[word] for word in cell["word_ids"]) == cell["quote"] and cell["line_id"], cell
                else:
                    assert cell["quote"] == ""


def engine_run(pdf_store, local_model, name):
    """(the extracted run of the named fixture, a function that gives its stub again: the model double's answers are used up by a run)."""
    if name == "BL-UTIL":
        run = bill_util(pdf_store, local_model)
        return run, lambda: run.stub_bill(bf.STUB_UTIL_WRONG, {**UTIL_FIELDS, **UTIL_WRONG_AMOUNTS})
    if name == "RC-ONLINE":
        run = receipt_online(pdf_store, local_model)[0]
        return run, lambda: online_stub(run)
    run = investment_fixture(pdf_store, local_model, "IN-BROK")
    run.stub(investment_fx.STUB_BROK, ending="18,000.00")
    run.extract()
    return run, lambda: run.stub(investment_fx.STUB_BROK, ending="18,000.00")


@pytest.mark.parametrize("name", ["BL-UTIL", "RC-ONLINE", "IN-BROK"])
def test_sc194_a_bills_receipts_and_investment_statements_engine_tables_are_the_tables_its_rows_requests_carried(pdf_store, local_model, name):
    run, stub = engine_run(pdf_store, local_model, name)
    result = run.run["result"]
    assert result["engine_tables"] and "pay_tables" not in result
    assert shown_tables(result["engine_tables"]) == request_tables(run) and request_tables(run)  # The oracle is the request, not the viewer code.
    assert_cells_are_words(result["engine_tables"], run.evidence)
    assert all(table["roles"] and set(map(int, table["roles"])) <= set(range(1, 12)) for table in result["engine_tables"])  # Cell 0 is the label; the roles are the engine's.
    assert "engine_tables" not in json.dumps(result["normalized"]) and "engine_tables" not in json.dumps(run.run["publication"])  # SC-198 compares both.
    first, sent = json.loads(json.dumps(result["engine_tables"])), request_tables(run)
    stub()
    again = run.extract(force=True)  # FR-211: Extract again gives equal tables.
    assert json.loads(json.dumps(again["result"]["engine_tables"])) == first and request_tables(run) == sent


def test_sc194_a_statements_engine_table_holds_its_heading_and_the_rows_as_printed(pdf_store, local_model):
    recorded, evidence = stored(pdf_store, local_model, sf.s_pages())
    recorded.run(s_replies())
    result = recorded.extraction["result"]
    [table] = result["engine_tables"]
    assert (table["page"], set(table)) == (1, TABLE_KEYS) and table["guesses"] == []
    assert [cell["quote"] for cell in table["header_rows"][0]["cells"]] == list(sf.HEADING4)
    assert [[cell["quote"] for cell in row["cells"]] for row in table["rows"]] == [[date, text, amount, balance] for _, date, text, amount, balance, _ in sf.S_ROWS]
    assert table["roles"] == {"0": "date", "1": "description", "2": "signed", "3": "balance"} and not any(row["total"] for row in table["rows"])
    assert_cells_are_words(result["engine_tables"], evidence)
    native = {cell.id for printed in evidence.pages[0].layout.tables for cell in printed.cells}
    assert all(cell["id"] in native for row in table["rows"] for cell in row["cells"] if cell["word_ids"])  # Find agrees with the saved citations.
    assert "engine_tables" not in json.dumps(result["normalized"]) and "engine_tables" not in json.dumps(recorded.extraction["publication"])
    first = json.loads(json.dumps(result["engine_tables"]))
    recorded.run(s_replies(), force=True)  # FR-211.
    assert json.loads(json.dumps(recorded.extraction["result"]["engine_tables"])) == first


def test_sc194_the_pay_stubs_pay_tables_are_chs_capture_and_engine_tables_is_empty(pdf_store, local_model):
    run = swapped_stub_run(pdf_store, local_model, paystub_fx.ps_pages())
    captured = json.loads(BASELINE.read_text(encoding="utf-8"))["ch5"]["named"]["PS"]["result"]["pay_tables"]
    assert json.loads(json.dumps(run.run["result"]["pay_tables"])) == captured
    assert run.run["result"]["engine_tables"] == []


def test_sc194_a_statement_page_the_engine_didnt_read_has_no_engine_table(pdf_store, local_model, engine_fault, spies):
    filed = Filed(pdf_store, local_model, "ST-FAULT")
    run, _ = filed.succeeded(lambda lines: tff.stub_w(lines, "RIGHT"))
    assert run["result"]["engine_tables"] == [] and extraction.REBUILD_FAILED in statement_record(filed, run)["issues"] + run["result"]["normalized"]["notes"]


# --- viewer_tables (a unit test on S and W) ----------------------------------------------------------------------------------------------------------------

def statement_reading(tmp_path, pages):
    result = fx.read_pdf(tmp_path, pages)
    return result, statement_tables.read(result, statement_type="bank", currency="USD")


def test_viewer_tables_on_s_has_the_heading_words_with_their_ids_and_every_row_in_printed_order(tmp_path):
    result, reading = statement_reading(tmp_path, sf.s_pages())
    [table] = statement_tables.viewer_tables(reading, result)
    words = {word.id: word.text for word in result.pages[0].layout.words}
    head = table["header_rows"][0]
    assert [cell["quote"] for cell in head["cells"]] == list(sf.HEADING4) and all(len(cell["word_ids"]) == 1 for cell in head["cells"])
    assert [[words[word] for word in cell["word_ids"]] for cell in head["cells"]] == [[text] for text in sf.HEADING4]
    assert [row["id"] for row in table["rows"]] == [f"{table['id']}-p1-row-{number}" for number in range(1, 6)] and head["id"] == f"{table['id']}-p1-head"
    assert [[cell["quote"] for cell in row["cells"]][1:3] for row in table["rows"]] == [[text, amount] for _, _, text, amount, _, _ in sf.S_ROWS]
    assert [cell["quote"] for cell in table["rows"][0]["cells"]] == ["09/18", sf.S_ROWS[0][2], "0.36", ""] and table["rows"][0]["cells"][3]["word_ids"] == []
    assert statement_tables.viewer_tables(reading, result) == [table]  # Pure: the same reading gives the same tables.


def test_viewer_tables_on_w_has_one_header_cell_per_column_and_the_roles_the_reading_decided(tmp_path):
    result, reading = statement_reading(tmp_path, sf.w_pages())
    [table] = statement_tables.viewer_tables(reading, result)
    assert [cell["quote"] for cell in table["header_rows"][0]["cells"]] == list(sf.HEADING5)
    assert table["roles"] == {0: "date", 1: "description", 2: "out", 3: "in", 4: "balance"}
    assert [[cell["quote"] for cell in row["cells"]] for row in table["rows"]] == [[date, text, out, deposit, balance] for _, date, text, out, deposit, balance, _ in sf.W_ROWS]


def test_viewer_tables_leaves_out_a_rejected_row_and_marks_a_candidate_balance_line_total(tmp_path):
    result, reading = statement_reading(tmp_path, sf.s_pages())
    [table] = reading.tables
    table.rows[1].reject = "No amount is printed."
    table.rows[-1].candidate = "closing"
    [shown] = statement_tables.viewer_tables(reading, result)
    assert [row["id"].rsplit("-", 1)[1] for row in shown["rows"]] == ["1", "3", "4", "5"]
    assert [row["total"] for row in shown["rows"]] == [False, False, False, True]
    table.kind = "other"
    assert statement_tables.viewer_tables(reading, result) == []  # A table the engine read nothing from is not shown.


def test_viewer_tables_shifted_continuation_page_gets_its_heading_and_date_cells_by_its_own_columns(tmp_path):
    """CR1-1: K3's page 2 (with its heading repeated) drawn 40 pt to the right. The engine reads it through the first page's columns moved by the page offset,
    so the viewer must too; page 1 and the recorded rows are as when nothing moves."""
    pages = tf.k3_pages()
    shifted_pages = [pages[0], *tf.shift([pages[1]], 40), pages[2]]
    (tmp_path / "shifted").mkdir()
    (tmp_path / "plain").mkdir()
    result, reading = statement_reading(tmp_path / "shifted", shifted_pages)
    plain_result, plain_reading = statement_reading(tmp_path / "plain", pages)
    [table] = reading.tables
    assert len([row for row in table.rows if not row.reject]) == 9 
    [plain_table] = plain_reading.tables
    assert plain_table.offsets == {3: pytest.approx(12)} and set(table.offsets) == {2, 3}  # Page 3's own 6 pt shift; the page-2 shift (40 pt) makes an offset on page 2.
    assert table.offsets[2] > 0 and table.offsets[3] == pytest.approx(plain_table.offsets[3])
    shown = [entry for entry in statement_tables.viewer_tables(reading, result) if entry["id"] == table.id]
    assert [entry["page"] for entry in shown] == [1, 2, 3]
    words = {number: {word.id: word.text for word in result.pages[number - 1].layout.words} for number in (1, 2, 3)}
    page_two = shown[1]
    head = page_two["header_rows"][0]["cells"]
    assert [cell["quote"] for cell in head] == ["Date", "Description", "Withdrawals", "Deposits", "Balance"]
    assert all(len(cell["word_ids"]) == 1 and words[2][cell["word_ids"][0]] == cell["quote"] for cell in head)
    assert [page_two["roles"][number] for number in range(5)] == [shown[0]["roles"][number] for number in range(5)] and page_two["roles"][0] == "date"
    for entry in shown:
        for row, source in zip(entry["rows"], [row for row in table.rows if row.page == entry["page"] and not row.reject]):
            assert [word for word in row["cells"][0]["word_ids"]] == source.dates[0].word_ids and row["cells"][0]["word_ids"]
            assert [word for word in source.dates[0].word_ids if word in words[entry["page"]]] == source.dates[0].word_ids
    assert [[cell["quote"] for cell in row["cells"]] for row in page_two["rows"]] == [[cell["quote"] for cell in row["cells"]]
            for row in [entry for entry in statement_tables.viewer_tables(plain_reading, plain_result) if entry["id"] == table.id][1]["rows"]]
    [plain_first] = [entry for entry in statement_tables.viewer_tables(plain_reading, plain_result) if entry["page"] == 1]
    assert [[cell["quote"] for cell in row["cells"]] for row in shown[0]["rows"]] == [[cell["quote"] for cell in row["cells"]] for row in plain_first["rows"]]
    assert [cell["quote"] for cell in shown[0]["header_rows"][0]["cells"]] == [cell["quote"] for cell in plain_first["header_rows"][0]["cells"]]


# --- SC-195: Find on a confirmation trade, through the API (SL-06, plan P11) ----------------------------------------------------------------------------------

def confirmation_find(env, confirmation_id, field=None):
    return env.client.get(f"/api/provenance/confirmation/{confirmation_id}", **({"params": {"field": field}} if field else {}))


def test_confirmation_provenance_a_trade_answers_from_its_saved_locator(env, local_model, spies):
    filed = Filed((env.store.library.inbox, env.store), local_model, "CF-GRID")
    run, _ = filed.succeeded()
    confirmation_id = run["publication"]["id"]
    trades = run["result"]["normalized"]["trades"]
    with filed.store.connection() as db:  # The API lists the trades in the order the confirmation was recorded (investment_events by id): one for one with the saved trades.
        listed = [(row["note"], row["amount_minor"]) for row in db.execute("SELECT note,amount_minor FROM investment_events WHERE confirmation_id=? ORDER BY id", (confirmation_id,))]
    assert listed == [(trade["name"], trade["amount_minor"]) for trade in trades]
    shown = env.client.get(f"/api/investments/confirmations/{confirmation_id}").json()["trades"]
    assert [(trade["name"], trade["amount"]["minor"]) for trade in shown] == listed
    for number, line in enumerate(tff.EXP_CF_GRID_LINES, 1):
        response = confirmation_find(env, confirmation_id, f"trade-{number}")
        assert response.status_code == 200, response.text
        found = response.json()["provenance"]
        assert found["kind"] == "extracted" and found["model"]["run"] == run["id"]
        assert found["document"] == {"id": filed.doc["id"], "page": 1, "lines": [line], "quote": trades[number - 1]["locator"]["quotes"][0]}
        assert "cells" not in found["document"]
        assert dict(filed.lines)[line].replace(" | ", " ").split() == found["document"]["quote"].replace(" | ", " ").split()  # The quote is the row's text.
    past = confirmation_find(env, confirmation_id, "trade-3").json()["provenance"]["document"]  # A trade past the end cites no line.
    assert (past["lines"], past["quote"], past["page"], past["id"]) == ([], None, None, filed.doc["id"])
    every = confirmation_find(env, confirmation_id).json()["provenance"]["document"]  # No field: every trade's lines in order, the first trade's quote.
    assert (every["lines"], every["quote"], every["page"]) == (tff.EXP_CF_GRID_LINES, trades[0]["locator"]["quotes"][0], 1)
    for bad in ("trade-0", "value", "trade-01", "trade-x"):
        refused = confirmation_find(env, confirmation_id, bad)
        assert refused.status_code == 400 and refused.json()["detail"] == "Ask for one trade as trade-N."
    unknown = confirmation_find(env, confirmation_id + 99, "trade-1")
    assert unknown.status_code == 400 and unknown.json()["detail"] == "Record not found."
    assert env.client.get("/api/provenance/confirmation/1.5").status_code == 422
    filed.check_untouched()


def test_confirmation_provenance_a_verified_confirmation_read_by_the_previous_version_answers_from_its_own_run(env, local_model, monkeypatch):
    filed = Filed((env.store.library.inbox, env.store), local_model, "CF-LABEL")
    with monkeypatch.context() as patch:
        patch.setattr(extraction, "EXTRACTION_VERSION", OLD_VERSION)
        first, _ = filed.succeeded()
    confirmation_id = first["publication"]["id"]
    Investments(filed.store, date(2026, 11, 30)).review_confirmation(confirmation_id, "verified")
    again, _ = filed.succeeded(force=True)
    assert again["publication"]["status"] == "kept_reviewed" and again["id"] != first["id"]
    found = confirmation_find(env, confirmation_id, "trade-1")
    assert found.status_code == 200, found.text
    assert found.json()["verification"] == "confirmed"
    provenance = found.json()["provenance"]
    assert provenance["model"]["run"] == first["id"]  # The run that recorded it, not the newer one that was kept out.
    assert provenance["document"]["lines"] == first["result"]["normalized"]["trades"][0]["locator"]["line_ids"] and provenance["document"]["lines"]


def test_confirmation_provenance_confirmation_part_picks_the_segment_whose_publication_entry_is_the_confirmation():
    def trade(name, line):
        return {"name": name, "locator": {"line_ids": [line], "quotes": [name]}}
    run = {"result_json": json.dumps({"segments": [{"normalized": {"trades": [trade("A", "page-1-line-1")]}}, {"normalized": {"trades": [trade("B", "page-2-line-1"), trade("C", "page-2-line-2")]}}]}),
           "publication_json": json.dumps({"segments": [{"record_type": "investment_valuation", "id": 4}, {"record_type": "investment_confirmation", "id": 4}]})}
    assert [t["name"] for t in provenance.confirmation_part(run, {"id": 4})] == ["B", "C"]  # The id alone is not enough: the entry's record type decides.
    assert provenance.confirmation_part(run, {"id": 5}) == []
    whole = {"result_json": json.dumps({"normalized": {"trades": [trade("A", "page-1-line-1")]}}), "publication_json": None}
    assert [t["name"] for t in provenance.confirmation_part(whole, {"id": 4})] == ["A"]
    assert provenance.confirmation_part(None, {"id": 4}) == [] and provenance.confirmation_part({"result_json": None, "publication_json": None}, {"id": 4}) == []


# --- SC-196: records saved before the change still resolve (SL-07, FR-203, FR-209) -------------------------------------------------------------------------
# S and RC-ONLINE are recorded with the previous-version double (the version label of the previous code, as SC-197 seeds): their rows carry
# `page-1-layout-table-1-row-…` line and cell ids. Expected values are CH-5's evidence links and requests and CH-7's resolutions in the committed baseline.

def plain(value):
    return json.loads(json.dumps(value, sort_keys=True, default=str))


def saved_links(store):
    with store.connection() as db:
        return [{"record_type": row[0], "locator": json.loads(row[1])} for row in db.execute("SELECT record_type, locator_json FROM financial_evidence_links ORDER BY id")]


def resolver(evidence):
    """CH-7's resolver: id -> word ids for a layout line id, a printed cell id and a printed row id (`{table.id}-row-{n}`), through the saved layouts."""
    found = {}
    for page in evidence.pages:
        if page.layout is None:
            continue
        for line in page.layout.lines:
            found[line.id] = list(line.word_ids)
        for table in page.layout.tables:
            rows = {}
            for cell in sorted(table.cells, key=lambda cell: (cell.row, cell.column)):
                found[cell.id] = list(cell.word_ids)
                rows.setdefault(cell.row, []).extend(cell.word_ids)
            for row, words in rows.items():
                found[f"{table.id}-row-{row}"] = words
    return found


def ids_in(value, found=None):
    """Every line id and cell id a locator or an evidence quote names, in order of appearance (CH-7's walk)."""
    found = [] if found is None else found
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ("line_ids", "cell_ids") and isinstance(child, list):
                found += [item for item in child if isinstance(item, str)]
            elif key in ("line_id", "cell_id") and isinstance(child, str):
                found.append(child)
            else:
                ids_in(child, found)
    elif isinstance(value, list):
        for child in value:
            ids_in(child, found)
    return found


def resolutions(links, result, evidence):
    """CH-7's shape for a record saved now: every id its locators and its saved result name, and the word ids each resolves to through the saved layout."""
    words, names = resolver(evidence), []
    saved = {key: value for key, value in plain(result).items() if key != "engine_tables"}  # The one key SL-04 adds on purpose (guard category (g)); CH-7 predates it.
    for source in (links, saved):
        names += [name for name in ids_in(source) if name not in names]
    return {"locator_line_ids": sorted({name for link in links for name in ids_in(link["locator"])}), "ids": {name: words.get(name) for name in names}}


def request_lines(requests):
    """(schema, line ids) per request: what CH-5 keeps of each."""
    return [(schema, [line.get("line_id") if isinstance(line, dict) else line for line in content.get("lines") or []]) for schema, content, _ in requests_of(requests)]


def baseline_of(name):
    return json.loads(BASELINE.read_text(encoding="utf-8"))["ch5"]["named"][name], json.loads(BASELINE.read_text(encoding="utf-8"))["ch7"][name]


def assert_evidence_lines_are_todays(evidence, requests, saved):
    """Step 4: the readings' evidence lines are CH-5's: the request's line ids, and a grid row one line `{table.id}-row-{n}` whose cells join with ` | `."""
    sent = request_lines(requests)
    assert sent == [(request["schema"], request["lines"]) for request in saved["requests"]]
    lines = {line.id: line.text for line in evidence_lines(evidence)}
    rows = {f"{table.id}-row-{row}": " | ".join(cell.text for cell in sorted((cell for cell in table.cells if cell.row == row), key=lambda cell: cell.column))
            for page in evidence.pages for table in page.layout.tables for row in range(table.rows)}
    assert rows and all(lines[row_id] == text for row_id, text in rows.items())
    assert {row_id for row_id in sent[0][1] if "-layout-table-" in row_id} == set(rows)  # Every grid row is a line a model reads, with CH-5's id.


def test_sc196_a_statement_recorded_by_the_previous_version_resolves_its_citations_provenance_and_text_index_as_before(env, local_model, monkeypatch):
    saved, ch7 = baseline_of("S")
    recorded, result = stored((env.store.library.inbox, env.store), local_model, sf.s_pages())
    with monkeypatch.context() as patch:
        patch.setattr(extraction, "EXTRACTION_VERSION", OLD_VERSION)  # The previous version's label, as the previous-version double of SC-197.
        recorded.run(s_replies())
    links = saved_links(env.store)
    cells = [cell for link in links if link["record_type"] == "transaction" for cell in link["locator"]["cell_ids"]]
    assert cells and all(cell.startswith("page-1-layout-table-1-row-") for cell in cells)  # The premise: S's rows cite printed cells.
    # 1. Every evidence line id and locator is CH-7's capture, and each id resolves through the saved layout to CH-7's word ids.
    assert plain(links) == saved["evidence_links"]
    found = resolutions(links, recorded.extraction["result"], result)
    assert found["locator_line_ids"] == ch7["locator_line_ids"] and found["ids"] == ch7["ids"]
    assert all(found["ids"].values())  # Find lights words for every id.
    # 2. A rebuilt row's provenance names its page, lines and cells (test_sc19_a_rebuilt_rows_provenance_names_its_file_page_lines_and_words).
    ids = [row[0] for row in env.sql("SELECT id FROM transactions WHERE statement_id=? ORDER BY id", recorded.record["id"])]
    locators = {txn: json.loads(locator) for txn, locator in env.sql("SELECT record_id,locator_json FROM financial_evidence_links WHERE record_type='transaction'")}
    s2 = ids[1]
    response = env.client.get(f"/api/provenance/transaction/{s2}")
    assert response.status_code == 200, response.text
    shown = response.json()["provenance"]["document"]
    wanted = [link["locator"] for link in saved["evidence_links"] if link["record_type"] == "transaction"][1]  # CH-5's second row, s2.
    assert locators[s2]["cell_ids"] == wanted["cell_ids"] and locators[s2]["line_ids"] == wanted["line_ids"]
    assert all(cell.startswith("page-1-layout-table-1-row-") for cell in wanted["cell_ids"])
    assert shown == {"id": recorded.doc["id"], "page": 1, "lines": wanted["line_ids"], "cells": wanted["cell_ids"], "quote": f"09/18 {sf.S_DESCRIPTIONS[1]} 0.02 0.38"}
    # 4. The evidence lines and the text index.
    assert_evidence_lines_are_todays(result, local_model["requests"], saved)
    row_id = "page-1-layout-table-1-row-4"  # s4's row: `09/20 | PAYROLL SYNTH WORKS | 1,500.00 | 1,500.00`.
    with env.store.connection() as db:
        text_index.index_run(db, recorded.parse_id)
    found_text = text_index.search(env.store, "PAYROLL SYNTH WORKS")
    passages = [passage for document in found_text["documents"] for passage in document["passages"]]
    assert passages and any(row_id in passage["line_ids"] and "09/20 | PAYROLL SYNTH WORKS | 1,500.00 | 1,500.00" in passage["text"] for passage in passages)
    around = text_index.document_lines(env.store, recorded.doc["id"], row_id)["lines"]
    assert {"line_id": row_id, "text": "09/20 | PAYROLL SYNTH WORKS | 1,500.00 | 1,500.00"} in around
    assert_ledger_healthy(env.store)


def test_sc196_a_receipt_recorded_by_the_previous_version_resolves_its_citations_and_provenance_as_before(env, local_model, monkeypatch):
    saved, ch7 = baseline_of("RC-ONLINE")
    with monkeypatch.context() as patch:
        patch.setattr(extraction, "EXTRACTION_VERSION", OLD_VERSION)
        run, _ = receipt_online((env.store.library.inbox, env.store), local_model)
    assert run.run["status"] == "succeeded", run.run["error"]
    links = saved_links(env.store)
    # 1. CH-7's capture: the same ids and locators, resolving to the same words.
    assert plain(links) == saved["evidence_links"]
    found = resolutions(links, run.run["result"], run.evidence)
    assert found["locator_line_ids"] == ch7["locator_line_ids"] and found["ids"] == ch7["ids"] and all(found["ids"].values())
    items = [link["locator"] for link in links if link["record_type"] == "receipt_item"]
    assert items and all(cell.startswith("page-1-layout-table-1-row-") for cell in [cell["cell_id"] for item in items for cell in item["cells"].values()])
    # 3. The receipt's provenance names the page, lines and cells of CH-7; its first item's locator resolves to the same words as CH-7's.
    receipt = next(link["locator"] for link in saved["evidence_links"] if link["record_type"] == "receipt")
    response = env.client.get(f"/api/provenance/receipt/{run.run['publication']['id']}")
    assert response.status_code == 200, response.text
    shown = response.json()["provenance"]["document"]
    assert shown["lines"] == receipt["line_ids"] and shown["page"] == 1 and shown["quote"] == receipt["quotes"][0]
    words = resolver(run.evidence)
    assert items[0]["line_ids"] and all(words[line_id] == ch7["ids"][line_id] for line_id in items[0]["line_ids"])
    for name, cell in items[0]["cells"].items():
        assert words[cell["cell_id"]] == cell["word_ids"] == ch7["ids"][cell["cell_id"]], name
    total = env.client.get(f"/api/provenance/receipt/{run.run['publication']['id']}", params={"field": "subtotal"}).json()["provenance"]["document"]
    cell = saved["result"]["summary_cell_evidence"]["subtotal"]
    assert total["lines"] == [cell["line_id"]] and total["cells"] == [cell] and words[cell["cell_id"]] == cell["word_ids"]
    # 4. The evidence lines of the reading are CH-5's.
    assert_evidence_lines_are_todays(run.evidence, run.local_model["requests"][run.before:], saved)
    assert_ledger_healthy(env.store)


def test_reimport_s_imported_through_pdf_import_then_again_marks_every_row_already_recorded_with_unchanged_table_ids_and_locators(env):
    ch6 = json.loads(BASELINE.read_text(encoding="utf-8"))["ch6"]["fixtures"]["s"]
    a = env.account("A")
    doc = env.add("s.pdf", sf.s_pages())
    first = env.ok_preview(doc, account_id=a)
    assert [(table["id"], table["kind"], table["rows"]) for table in first["tables"]] == [(table["id"], table["kind"], table["rows"]) for table in ch6["tables"]]  # FR-209: the table ids.
    assert [(row["key"], row["table_id"], row["row"], row["cell_ids"], row["line_ids"]) for row in first["rows"]] == \
           [(row["key"], row["table_id"], row["row"], row["cell_ids"], row["line_ids"]) for row in ch6["rows"]]
    assert {row["status"] for row in first["rows"]} == {"new"} and first["counts"]["new"] == 5
    result = env.ok_import(doc, reading=first["reading_id"], account_id=a)
    assert (result["inserted"], result["duplicates"]) == (5, 0)
    saved = [json.loads(locator) for (locator,) in env.sql("SELECT locator_json FROM financial_evidence_links WHERE record_type='transaction' ORDER BY id")]
    assert [(locator["table_id"], locator["row"], locator["cell_ids"], locator["line_ids"]) for locator in saved] == \
           [(row["table_id"], row["row"], row["cell_ids"], row["line_ids"]) for row in ch6["rows"]]  # The import's saved locators are the old reader's ids.
    again = env.ok_preview(doc, account_id=a)
    assert [row["status"] for row in again["rows"]] == ["already_recorded"] * 5 and again["counts"]["new"] == 0 and again["counts"]["already_recorded"] == 5
    assert [(row["key"], row["table_id"], row["row"], row["cell_ids"]) for row in again["rows"]] == [(row["key"], row["table_id"], row["row"], row["cell_ids"]) for row in ch6["rows"]]
    second = env.ok_import(doc, reading=again["reading_id"], account_id=a)
    assert (second["inserted"], second["duplicates"]) == (0, 5)
    assert env.sql("SELECT count(*) FROM transactions WHERE account_id=?", a)[0][0] == 5  # No new duplicates.
    after = [json.loads(locator) for (locator,) in env.sql("SELECT locator_json FROM financial_evidence_links WHERE record_type='transaction' ORDER BY id")]
    assert {(locator["table_id"], locator["row"], tuple(locator["cell_ids"])) for locator in after} == {(row["table_id"], row["row"], tuple(row["cell_ids"])) for row in ch6["rows"]}  # The second import's evidence names the same cells.
