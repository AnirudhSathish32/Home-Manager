"""The investment layout generator through the real reader, the holding engine and Record (specs/pdf-table-engine-investments/test-contract.md SC-187, SC-189; FR-198, FR-201).

Every one of the seeded files (`investment_engine_generator.CASES`, files of 1 to 3 accounts, brokerage, retirement plan and HSA, some of two pages) is written with
`make_pdf`, read by the real PDF reader and recorded through the real services with the contract's `local_model` stubs. The stubs are drawn from the case's own inputs:
the classification, each account's summary (institution, account name and number, the period, the currency and the ending value) and each holding's description,
identifier and class citing its printed line; in every second file the numbers the stub gives (quantity, price, value, cost basis, the ending value) are wrong, and the
rest right, so a copy that took the model's number would miss. Every expected value comes from the generator's inputs (`evals/investment_pdf_layouts.py`), never from the
engine: each holding's value, printed quantity, price (and its text when it is not whole minor units), cost basis and class, the ending value, cash printed apart, the
checks Record counts, the guesses the print leaves to the engine and where the file splits. A miss prints the seed, the case index and the layout choices.

`generator_only` tests need no store and no model: they read each file and compare the engine's holding rows with the expected rows. The `diagnose` tests run
`scripts/statement_diagnose.py <pdf> investment` as a subprocess with `-I` (SC-189).
"""

from collections import Counter
from decimal import Decimal
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from evals import investment_pdf_layouts as layouts
from home_manager.documents.extraction import INVESTMENT_SPLIT_NOTE
from home_manager.documents.layout_context import evidence_lines
from home_manager.finance import investment_tables
from home_manager.finance.investments import Investments
import investment_engine_fixtures as ifx
import investment_engine_generator as gen
import pdf_import_fixtures as fx
from test_investment_engine_record import NOT_GRID, Inv, no_network, started  # noqa: F401 - no_network is the autouse C-net fixture
from test_pdf import make_pdf, pdf_store  # noqa: F401

# Engine defects the generator found are listed here as strict expected failures until the engine is fixed (none now). Each such case is still judged in full, so it fails
# loudly once the engine is fixed.
ESCALATED_RECORD = {}
ESCALATED_ROWS = {}


def escalated(index, table):
    return [pytest.mark.xfail(strict=True, reason=table[index])] if index in table else []


CASES = [pytest.param(index, marks=escalated(index, ESCALATED_RECORD), id=f"case{index}") for index in range(gen.CASES)]
ROW_CASES = [pytest.param(index, marks=escalated(index, ESCALATED_ROWS), id=f"case{index}") for index in range(gen.CASES)]
GUESS_NOTE = re.compile(r"^Page \d+: the cost basis column was taken as the left of the two that make the gain\.$")


def context(case, index, seed=gen.SEED):
    return f"seed {seed} case {index}: layout {case.choices}"


def collapse(text):
    return " ".join(text.replace("|", " ").split())


def read(case, folder):
    result = fx.read_pdf(folder, case.pages)
    assert [page.method for page in result.pages] == ["embedded_text"] * len(case.pages)
    return result


def printed(minor, case):
    return layouts.amount(minor, case.choices["currency"] == "JPY")


# --- generator_only: the engine's holding rows against the generator's holdings -------------------------------------------------------------------------

def expected_rows(case):
    """Every printed row of every account as the engine should read its cells: (label, quantity, price, value, cost basis) as printed (None where not printed)."""
    jpy = case.choices["currency"] == "JPY"
    found = Counter()
    for account in case.accounts:
        for row in account["printed"]:
            cost = layouts.amount(row["cost"], jpy) if row["cost"] is not None and case.choices["cost"] != "none" else None
            found[(collapse(row["label"]), row["quantity"], row["price_text"], layouts.amount(row["value"], jpy), cost)] += 1
    return found


def engine_rows(case, reading):
    """The same tuples from the engine: each part of the file read on its own lines, the cells by the roles it decided."""
    found = Counter()
    lines = [line for line in evidence_lines(reading) if line.text.strip()]
    whole = investment_tables.read(reading, case.choices["currency"])
    parts = investment_tables.account_parts(whole, lines)
    for number, part in enumerate(parts.parts):
        held = investment_tables.for_lines(whole, investment_tables.part_line_ids(lines, part))
        labels = [row["label"] for row in case.accounts[number]["printed"]]
        cited = {line.id for line in lines if any(line.text.startswith(label) for label in labels)}  # The model's rows cite their own lines (FR-183).
        held = investment_tables.choose(held, cited)
        for table, roles in zip(held.reading.tables, held.roles):
            by_role = {role: column for column, role in roles.roles.items() if role in ("quantity", "price", "value", "cost_basis")}
            for row in table.rows:
                texts = {role: row.cells[column].text for role, column in by_role.items() if column in row.cells}
                found[(collapse(row.label), texts.get("quantity"), texts.get("price"), texts.get("value"), texts.get("cost_basis"))] += 1
    return found, parts, held


@pytest.mark.parametrize("index", ROW_CASES)
def test_generator_only_case_engine_rows_are_exact(index, tmp_path):
    case = gen.layout(index)
    where = context(case, index)
    reading = read(case, tmp_path)
    got, parts, _ = engine_rows(case, reading)
    wanted = expected_rows(case)
    assert got == wanted, f"{where}: missing {wanted - got}, extra {got - wanted}"
    assert len(parts.parts) == len(case.accounts) and parts.certain, f"{where}: {len(parts.parts)} parts, {parts.reason}"
    assert [part.last_four for part in parts.parts] == [account["last_four"] for account in case.accounts], where


# --- Record: every file through the real services ------------------------------------------------------------------------------------------------

class Generated(Inv):
    """One generated file, read and then extracted through the real services; every answer of the model double is drawn from the case's answers."""

    def own(self, account):
        pages = tuple(f"page-{number}-" for number in range(account["first_page"] + 1, account["first_page"] + account["pages"] + 1))
        return [line for line in self.lines if line.id.startswith(pages) and line.text.strip()]

    def find(self, account, text):
        own = self.own(account)
        return next((line for line in own if line.text.startswith(text)), None) or next(line for line in own if text in line.text)

    def cites(self, account, text, quote=None):
        line = self.find(account, text)
        return [{"line_id": line.id, "quote": quote or line.text}]

    def summary(self, account, ending):
        field = lambda value, label, quote=None: {"value": value, "status": "proposed", "evidence": self.cites(account, label, quote or value)}  # noqa: E731
        institution = account["institution"]
        return {"institution": field(institution, institution), "account_name": field(account["name"], "Account Number", account["name"]),
                "account_reference": field(account["last_four"], "Account Number", account["last_four"]), "period_end": field("2026-10-31", "Statement Period", "10/31/2026"),
                "ending_value": {"value": ending, "status": "proposed", "evidence": self.cites(account, account["ending_label"])}, "currency": field(account["currency"], institution, institution)}

    def entries(self, account, right, jpy):
        empty = {"activity_type": None, "contribution_source": None, "date": None}
        found = []
        for row in account["printed"]:
            numbers = [row["quantity"], row["price_text"], layouts.amount(row["value"], jpy), layouts.amount(row["cost"], jpy) if row["cost"] is not None else None]
            if not right:
                numbers = [self.wrong(text) for text in numbers]
            found.append({"row_type": "holding", "description": row["description"], "identifier": row["identifier"], "instrument_class": row["klass"], **empty,
                          "quantity": numbers[0], "price": numbers[1], "amount": numbers[2], "cost_basis": numbers[3], "rate": row["rate"],
                          "maturity_date": f"{row['maturity'][6:]}-{row['maturity'][:2]}-{row['maturity'][3:5]}" if row["maturity"] else None,
                          "evidence": self.cites(account, row["label"])})
        return {"entries": found}

    @staticmethod
    def wrong(text):
        """A number the print does not hold: one more than the printed one (the engine copies the print, never this)."""
        if text is None:
            return None
        places = len(text.split(".")[1]) if "." in text else 0
        return f"{Decimal(text.replace(',', '')) + 1:,.{places}f}"

    def answer(self, case, index):
        """The contract's `local_model` by schema, one answer per account in file order: the classification once, each account's summary and holdings."""
        right = index % 2 == 0
        jpy = case.choices["currency"] == "JPY"
        first = case.accounts[0]
        summaries, entries = [], []
        for account in case.accounts:
            ending = layouts.amount(account["ending"], jpy)
            summaries.append(self.summary(account, ending if right else self.wrong(ending)))
            entries.append(self.entries(account, right, jpy))
        one = summaries[0]
        classified = {"document_type": "investment_statement", "evidence": self.cites(first, first["institution"]), "issuer": one["institution"], "document_date": one["period_end"]}
        self.local_model["by_schema"] = {"Classification": [classified], "InvestmentStatementSummary": summaries, "InvestmentLines": entries}
        self.before = len(self.local_model["requests"])


def recorded(pdf_store, local_model, case, index):
    run = started(pdf_store, local_model, case.pages, name=f"generated-{index}.pdf")
    run.__class__ = Generated
    run.answer(case, index)
    run.extract()
    return run


def expected_holdings(case, account):
    """The contract's (name, class, identifier, value, quantity, price minor, price text, cost basis) of each holding the account should store."""
    jpy = case.choices["currency"] == "JPY"
    keep_cost = case.choices["cost"] != "none"
    found = [(row["description"], row["klass"], row["identifier"], row["value"], row["quantity"], row["price_minor"], row["price_note"], row["cost"] if keep_cost else None)
             for row in account["printed"]]
    cash = account["cash_apart"]
    if cash is not None:
        found.append((cash["label"], "cash", None, cash["value"], None, None, None, None))
    return found, jpy


def part_of(run, case, number):
    """(normalized, published, guesses) of the file's `number`th account: the whole record for one account, the segment's for a split file."""
    if len(case.accounts) == 1:
        return run.normalized, run.run["publication"], run.guesses
    result = run.run["result"]["segments"][number]["normalized"]
    return result, run.run["publication"]["segments"][number], (result.get("details") or {}).get("guesses", [])


def allowed_note(note, case):
    return bool(GUESS_NOTE.match(note)) or (len(case.accounts) > 1 and note == INVESTMENT_SPLIT_NOTE.format(count=len(case.accounts)))


@pytest.mark.parametrize("index", CASES)
def test_case_every_holding_ending_value_and_split_is_exact_through_record(index, pdf_store, local_model):
    case = gen.layout(index)
    where = context(case, index)
    run = recorded(pdf_store, local_model, case, index)
    assert Counter(run.asked()) == Counter({"Classification": 1, "InvestmentStatementSummary": len(case.accounts), "InvestmentLines": len(case.accounts)}), where
    for request in [*run.requests("InvestmentStatementSummary"), *run.requests("InvestmentLines")]:
        assert all(NOT_GRID not in table["table_id"] for table in request.get("reported_tables", [])), where  # C-no-grid.
    with run.store.connection() as db:
        segments = db.execute("SELECT count(*) FROM document_segments WHERE document_id = ?", (run.doc["id"],)).fetchone()[0]
        accounts = db.execute("SELECT count(*) FROM investment_accounts").fetchone()[0]
    assert segments == (len(case.accounts) if len(case.accounts) > 1 else 0), f"{where}: {segments} segments"
    assert accounts == len(case.accounts), f"{where}: {accounts} accounts"
    for number, account in enumerate(case.accounts):
        normalized, published, guesses = part_of(run, case, number)
        holdings, jpy = expected_holdings(case, account)
        tail = f"|{account['last_four']}|{account['currency']}"
        with run.store.connection() as db:
            account_id = ifx.c_account(db, tail, account["ending"])
            ifx.c_holdings(db, account_id, holdings)
            ifx.c_money(db)
        assert published["account_id"] == account_id, where
        assert normalized["issues"] == [], f"{where}: account {number}: {normalized['issues']}"
        ifx.c_issues(Investments(run.store).valuation(published["id"])["issues"], [])
        assert normalized["cross_checks"] == account["checks"], f"{where}: account {number}: checks {normalized['cross_checks']} != {account['checks']}"
        assert sorted(guess["kind"] for guess in guesses) == sorted(account["guesses"]), f"{where}: account {number}: guesses {guesses}"
        notes = normalized.get("notes", [])
        assert all(allowed_note(note, case) for note in notes), f"{where}: account {number}: notes {notes}"
        cash = [holding["name"] for holding in normalized["holdings"] if holding["instrument_class"] == "cash"]
        assert len(cash) == sum(1 for row in account["holdings"] if row["cash"]), f"{where}: cash {cash}"


# --- generator_only: the generator's own rules and its coverage ----------------------------------------------------------------------------------

def test_generator_only_twice_gives_byte_identical_pdfs(tmp_path):
    for index in range(gen.CASES):
        first, second = gen.layout(index), gen.layout(index)
        assert first == second, context(first, index)
        one = gen.build(tmp_path / f"one-{index}.pdf", first).read_bytes()
        two = gen.build(tmp_path / f"two-{index}.pdf", second).read_bytes()
        assert one == two, context(first, index)


def test_generator_only_another_seed_gives_other_files():
    assert [gen.layout(index, seed=gen.SEED + 1).pages for index in range(5)] != [gen.layout(index).pages for index in range(5)]


def test_generator_only_every_amount_the_generator_made_is_exact():
    """The generator's sums hold by construction: holdings and cash printed apart and accrued interest make the ending value, a section total is its rows', a block makes
    its ending value, a value is quantity x price half up (per 100 for a bond) within the printed price's rounding."""
    for index in range(gen.CASES):
        case = gen.layout(index)
        where = context(case, index)
        jpy = case.choices["currency"] == "JPY"
        for account in case.accounts:
            held = sum(row["value"] for row in account["printed"])
            apart = account["cash_apart"]["value"] if account["cash_apart"] else 0
            assert held + apart + (account["accrued"] or 0) == account["ending"], where
            if account["holdings_total"] is not None:
                assert account["holdings_total"] == held, where
            for section in account["sections"]:
                assert section["total"] == sum(row["value"] for row in account["printed"] if row["section"] == section["title"]), where
            block = account["block"]
            if block is not None:
                assert block["beginning"] + sum(block["flows"]) + block["change"] == block["ending"] == account["ending"], where
            for row in account["printed"]:
                if row["quantity"] is None:
                    continue
                scale = Decimal(1 if jpy else 100)
                exact = row["quantity_value"] * row["price_value"] / (100 if row["per_100"] else 1) * scale
                places = len(row["price_text"].split(".")[1]) if "." in row["price_text"] else 0
                assert abs(exact - row["value"]) <= row["quantity_value"] * Decimal(10) ** -places * scale / 2 + 1, where


REQUIRED = [f"kind:{kind}" for kind in ("brokerage", "plan", "hsa")] + [f"heading:{style}" for style in ("known1", "known2", "unknown1", "unknown2", "none")] + [
    f"order:{order}" for order in ("qpv", "pqv", "vqp", "value_only")] + [f"symbol:{symbol}" for symbol in ("column", "label", "none")] + [
    f"qdec:{count}" for count in range(5)] + [f"pdec:{count}" for count in (2, 3, 4)] + [f"accounts:{count}" for count in (1, 2, 3)] + [
    f"block:{style}" for style in ("none", "one", "two", "two_odd", "two_swapped")] + [
    "pages:2", "currency:whole", "rounded", "value_only", "cash:value_only", "per_100", "cost", "gain", "unit_cost", "prior", "pct", "sections", "cash:row", "cash:apart",
    "accrued", "balance_by_source", "activity", "wrap", "joined", "symbol_cell", "ticker_label", "holdings_total", "guess:cost_column"]


def test_generator_only_every_variation_the_spec_lists_is_covered_at_least_once():
    """SC-187: the run covers each FR-198 variation, asserted from the cases' choices; a missing one prints what was seen."""
    seen = Counter()
    for index in range(gen.CASES):
        seen.update(layouts.variations(gen.layout(index)))
    missing = [tag for tag in REQUIRED if not seen[tag]]
    assert not missing, f"seed {gen.SEED}: not covered: {missing}; seen {sorted(seen)}"
    assert gen.CASES >= 100


def test_generator_only_a_headless_table_never_prints_price_left_of_quantity_with_every_quantity_at_two_decimals():
    """G1 (R2): such a table is read swapped, so the generator gives it a whole-number quantity."""
    for index in range(gen.CASES):
        case = gen.layout(index)
        if case.choices["qp"] and case.choices["order"] == "pqv" and case.choices["heading"] not in ("known1", "known2"):
            assert any(row["decimals"] is not None and row["decimals"] < 2 for account in case.accounts for row in account["printed"] if row["quantity"] is not None), context(case, index)


# --- SC-189: the `investment` diagnose mode ---------------------------------------------------------------------------------------------------------

PROBE = Path(__file__).resolve().parents[1] / "scripts" / "statement_diagnose.py"
FOLDER = re.compile(r"^temporary folder: (.+)$", re.MULTILINE)
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b")
MONEY = re.compile(r"\d[\d,]*\.\d{2,}")
# SC-189's list: the fixtures' words, headings, account digits, amounts and quantities as printed and in minor units, and dates in both forms.
FORBIDDEN = (
    "SYNTH", "BROKERAGE", "TOTAL", "MARKET", "ETF", "BOND", "INDEX", "GROWTH", "SYMX", "SYBX", "SYGC", "SYSP", "S&P", "Sweep", "Household", "Individual", "Roth", "IRA",
    "Account Number", "Statement Period", "Description", "Symbol", "Quantity", "Price", "Market Value", "Cost Basis", "Gain/Loss", "% of Account", "This Period", "Year to Date",
    "Beginning Value", "Deposits", "Withdrawals", "Dividends", "Fees", "Change in Value", "Ending Value", "Total Account Value", "XXXX", "1111", "2222",
    "17,400.00", "15,000.00", "500.00", "2,500.00", "200.00", "700.00", "45.10", "310.55", "10.00", "40.00", "264.90", "929.45", "18,000.00", "10,000.00", "8,000.00", "2,000.00",
    "3,573.56", "3,600.00", "26.44", "3,002.50", "502.50", "1,423.94", "250.00", "23.4567", "120.10", "152.347", "55.6%", "19.9%", "16.7%", "7.9%", "5,250.00", "23,250.00",
    "525.00", "100.0%", "1740000", "1800000", "1000000", "357356", "300250", "142394", "525000", "2325000", "2346", "12010", "10/01/2026", "2026-10-01", "10/31/2026", "2026-10-31")


def probe(path, tmp_path, mode="investment"):
    """The `investment` mode as a subprocess with `-I`; its temporary folder goes to a folder of the test's own, so what it leaves behind can be counted. Returns (the run,
    its output less the line naming the temporary folder, the folder it named)."""
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    done = subprocess.run([sys.executable, "-I", str(PROBE), str(path), mode], capture_output=True, text=True, timeout=180, check=False,
                          env={**os.environ, "TMPDIR": str(scratch), "TEMP": str(scratch), "TMP": str(scratch)})
    assert list(scratch.iterdir()) == [], f"the probe left {list(scratch.iterdir())} behind"
    named = FOLDER.search(done.stdout)
    assert done.returncode != 0 or named is not None, "the probe named no temporary folder"
    folder = Path(named.group(1)) if named else None
    assert folder is None or folder.parent == scratch and not folder.exists(), f"the temporary folder {folder} is still there"
    return done, FOLDER.sub("", done.stdout), folder


def written(tmp_path, name, pages):
    path = tmp_path / name
    make_pdf(path, pages)
    return path


def test_diagnose_in_brok_and_in_multi_print_counts_roles_and_the_split_and_none_of_the_fixtures_words(tmp_path, local_model):
    """SC-189: per page the holding tables, each column's edges and zone as whole percents of the page width, its role and how it was decided, the counts, C1 - C3 as
    yes / no / not printed and the accounts' pages are printed; no fixture word, heading, ticker, digit, amount, quantity or date is; the temporary folder it named is gone;
    no model was asked."""
    brok, brok_out, _ = probe(written(tmp_path, "brok.pdf", ifx.FIXTURES["IN-BROK"]()), tmp_path)
    multi, multi_out, _ = probe(written(tmp_path, "multi.pdf", ifx.FIXTURES["IN-MULTI"]()), tmp_path)
    assert brok.returncode == 0 and multi.returncode == 0, (brok.stderr[-300:], multi.stderr[-300:])
    assert "holding tables: 1   rows: 4   joined lines: 0   sections: 0   unplaced lines: 0" in brok_out
    assert "anchors by kind: beginning value 1, flows 4, change in value 1, ending value 2   other tables by kind: none (0 rows)" in brok_out
    assert "guesses by kind: none" in brok_out and "account 1 (pages 1): C1 yes   C2 yes   C3 yes" in brok_out and "1 account: pages 1" in brok_out
    for role, how in (("quantity", "product"), ("price", "product"), ("value", "product"), ("cost_basis", "arithmetic"), ("gain", "arithmetic")):
        assert f"role {role}  decided by: {how}" in brok_out, role
    assert re.search(r"amount  right  edge \d+%  extent \d+%–\d+%  zone \d+%–\d+%  role value", brok_out)
    assert "2 accounts: pages 2, 3" in multi_out
    assert "account 1 (pages 2): C1 yes   C2 yes   C3 not printed" in multi_out and "account 2 (pages 3): C1 yes   C2 yes   C3 not printed" in multi_out
    assert multi_out.count("=== Page ") == 3 and "other tables by kind: household 1 (2 rows)" in multi_out
    for name, output in (("IN-BROK", brok_out), ("IN-MULTI", multi_out)):
        assert [text for text in FORBIDDEN if text in output] == [], name
        assert not DATE.search(output) and not MONEY.search(output), name
    assert local_model["requests"] == []  # The probe needs no model.


def probed_cases():
    """Generated files for the probe: the first file of each kind, of each number of accounts and of each number of pages, and a whole-number currency."""
    found = {}
    for index in range(gen.CASES):
        choices = gen.layout(index).choices
        found.setdefault(f"kind-{choices['kind']}", index)
        found.setdefault(f"accounts-{choices['accounts']}", index)
        found.setdefault(f"pages-{choices['pages']}", index)
        found.setdefault(f"currency-{choices['currency']}", index)
        found.setdefault(f"cash-{choices['cash']}", index)
        found.setdefault(f"block-{choices['block']}", index)
    return sorted(set(found.values()))


@pytest.mark.parametrize("index", probed_cases())
def test_diagnose_generated_file_prints_no_document_text_amounts_or_dates(index, tmp_path):
    """FR-201: the probe runs on a generated PDF; its output holds no word, ticker, account digit, amount, quantity or date the document prints, only shapes and counts, and
    it reports the file's accounts and their pages as the generator printed them and the holding rows it found."""
    case = gen.layout(index)
    pdf = gen.build(tmp_path / "statement.pdf", case)
    done, output, _ = probe(pdf, tmp_path)
    where = context(case, index)
    assert done.returncode == 0, f"{where}: {done.stderr[-300:]}"
    texts = [text for page in case.pages for _, _, text, *_ in page["items"]]
    words = {word for text in texts for word in re.findall(r"[A-Z][A-Za-z]{2,}", text)} - {"Page"}
    leaked = sorted(word for word in words if re.search(rf"(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])", output))
    assert not leaked, f"{where}: the probe printed document words {leaked}"
    assert not DATE.search(output) and not MONEY.search(output), f"{where}: the probe printed a date or an amount"
    for account in case.accounts:
        assert account["last_four"] not in output, f"{where}: the probe printed an account number"
    printed_amounts = {found for text in texts for found in re.findall(r"\d[\d,]{3,}(?:\.\d+)?", text)}
    assert not any(re.search(rf"(?<![\d,.]){re.escape(found)}(?![\d,.])", output) for found in printed_amounts), f"{where}: the probe printed an amount"
    assert f"=== Page {len(case.pages)} ===" in output and f"=== Page {len(case.pages) + 1} ===" not in output, where
    rows = sum(int(found) for found in re.findall(r"holding tables: \d+   rows: (\d+)", output))
    assert rows == sum(len(account["printed"]) for account in case.accounts), f"{where}: {rows} rows"
    if len(case.accounts) > 1:
        spans = [str(account["first_page"] + 1) for account in case.accounts]
        assert f"{len(spans)} accounts: pages {', '.join(spans)}" in output, f"{where}: {output[-300:]}"
    else:
        assert "1 account: pages " in output, where
    assert not re.search(r"C[123] no\b", output), f"{where}: a check did not hold: {output[-300:]}"  # Every generated file's checks hold (SC-187).


def test_diagnose_needs_no_model_and_a_file_that_is_no_statement_still_gives_counts(tmp_path):
    """No model is configured for the probe (it needs none), and a file that is no statement gives counts, not an error."""
    path = written(tmp_path, "plain.pdf", [{"items": [(40, 700, "Just a note"), (40, 40, ifx.FOOTER)]}])
    done, output, _ = probe(path, tmp_path)
    assert done.returncode == 0 and "holding tables: 0" in output and "Just" not in output and "note" not in output, (output[-300:], done.stderr[-300:])
    assert "1 account: pages 1" in output
