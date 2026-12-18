"""The eval suite (evals/) on synthetic data only: grading, the local-only guard, intake, a full run and the summary allowlist."""

import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import zipfile

import pytest

from evals import intake
from evals.corpus import TAGS, Corpus
from evals.graders import (
    BILL_GUESS_KINDS,
    FAILURE_KINDS,
    GUESS_KINDS,
    INVESTMENT_GUESS_KINDS,
    RECEIPT_GUESS_KINDS,
    arithmetic,
    bill_reader,
    compare,
    failure_kind,
    grade,
    grade_stubs,
    guess_counts,
    match_rows,
    pay_reader,
    receipt_reader,
    same_name,
    score,
    split_is_right,
    table_reader,
)
from evals.guard import GuardError, _hook, check_server
from evals.report import SUMMARY_FORMAT, case_pass, check_summary, rebuild
from evals.run import load_config, receipt_readers, run
from evals.synthetic import (
    BILL_FILES,
    BILL_SEED,
    INVESTMENT_FILES,
    INVESTMENT_SEED,
    PAYSTUB_FILES,
    PAYSTUB_SEED,
    RECEIPT_FILES,
    RECEIPT_SEED,
    TOTAL_BILL_FILES,
    aligned_bill,
    aligned_investment,
    aligned_paystub,
    aligned_receipt,
    documents,
    money,
    write_case,
)
from evals.synthetic import create as create_synthetic
from home_manager.core.answers import CRITICAL as CRITICAL_FIELDS
from home_manager.core.answers import ROWS, Answers, FieldAnswer, empty_answers
from home_manager.core.money import EXPONENTS
from home_manager.documents.layout_context import evidence_lines
from home_manager.documents.pdf_reader import complete_pdf, read_result, worker
from home_manager.finance.statement_dates import Rebuild
from home_manager.library.storage import digest_file
from model_server import spans_answer, vision_answer
from test_donations import DESCRIBE, extracted  # noqa: F401
from test_extraction import MISSING, RECEIPT, classification, identity, receipt, receipt_items, receipt_summary  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


def receipt_answers(**states):
    answers = empty_answers("receipt", {"merchant": "Local Test Cafe", "purchase_date": "2026-09-22", "currency": "USD", "subtotal_minor": 2000,
                                        "tax_minor": 200, "tip_minor": 300, "total_minor": 2500,
                                        "items": [{"description": "LATTE", "line_total_minor": 500}, {"description": "LATTE", "line_total_minor": 500},
                                                  {"description": "SANDWICH", "line_total_minor": 1000}]})
    for name, state in states.items():
        answers.fields[name].state = state
    return answers


# Grading ---------------------------------------------------------------------------------------------------------

def test_mismatches_get_one_category_each():
    assert compare("total_minor", 2500, 2500) is None and compare("total_minor", None, None) is None
    assert [compare("total_minor", 2500, value) for value in (None, -2500, 250, 25000, 2600, 2050, 1234)] == [
        "missing", "sign", "scale", "scale", "digit", "digit", "wrong_value"]
    assert compare("tip_minor", None, 300) == "invented"
    assert [compare("purchase_date", "2026-09-04", value) for value in ("2026-04-09", "2025-09-04", "2026-09-05")] == ["date_swap", "year", "wrong_value"]
    assert compare("currency", "USD", "CAD") == "wrong_value"
    assert same_name("Costco", "COSTCO WHOLESALE #123") and same_name("Local Test Cafe Inc", "LOCAL TEST CAFE")
    assert not same_name("Target", "Walmart") and not same_name("Ab", "Ab Foods")


def test_rows_match_as_a_multiset_and_count_duplicates():
    expected = [{"description": "LATTE", "line_total_minor": 500}] * 2 + [{"description": "SANDWICH", "line_total_minor": 1000}]
    predicted = [{"description": "LATTE", "line_total_minor": 500}] * 3 + [{"description": "WATER", "line_total_minor": 100}]
    pairs, missing, extra, duplicate = match_rows("receipt", expected, predicted)
    assert (len(pairs), missing, extra, duplicate) == (2, 1, 1, 1)


def test_only_checked_fields_and_complete_rows_are_scored():
    answers = receipt_answers(total_minor="correct", merchant="fixed")
    graded = grade(answers, {"merchant": "LOCAL TEST CAFE", "total_minor": 250, "tip_minor": 999, "items": []})
    assert graded["fields"]["total_minor"] == {"checked": True, "correct": False, "error": "scale", "state": "correct"}
    assert graded["fields"]["merchant"]["correct"] and graded["fields"]["tip_minor"] == {"checked": False, "correct": None, "error": None}
    assert graded["rows"] == {"scored": False} and graded["document"] == {"checked_fields": 2, "fully_checked": False, "perfect": None}
    everything = Answers.model_validate({**receipt_answers().model_dump(), "rows_state": "correct", "rows_complete": True,
                                         "fields": {name: {"value": answer.value, "state": "correct"} for name, answer in receipt_answers().fields.items()}})
    record = {**{name: answer.value for name, answer in everything.fields.items()}, "items": everything.rows}
    assert grade(everything, record)["document"] == {"checked_fields": 8, "fully_checked": True, "perfect": True}
    assert grade(everything, record)["arithmetic"] is True and score(grade(everything, record)) == 1.0
    assert grade(everything, None)["fields"]["total_minor"]["error"] == "missing" and grade(everything, None)["arithmetic"] is None
    # One wrong field of 8 and one of 3 rows missing: 9 of 11 right.
    assert score(grade(everything, {**record, "tip_minor": 30, "items": record["items"][:2]})) == 9 / 11
    assert score(None) == 0.0 and score(grade(receipt_answers(), record)) is None  # Nothing was checked.



def test_answers_format_1_reads_as_2_with_the_receipt_kind_unchecked_and_a_kind_must_be_one_of_the_four():
    """A donation file or saved check from before the kind was checked still loads; its receipts' kinds are never scored."""
    old = receipt_answers(total_minor="correct").model_dump()
    old["format"], old["fields"] = "home-manager-answers/1", {name: value for name, value in old["fields"].items() if name != "receipt_kind"}
    upgraded = Answers.model_validate_json(json.dumps(old))
    assert upgraded.format == "home-manager-answers/2" and upgraded.fields["receipt_kind"].model_dump() == {"value": None, "state": "unchecked"}
    assert list(upgraded.fields)[0] == "receipt_kind" and upgraded.fields["total_minor"].state == "correct"
    assert grade(upgraded, {"receipt_kind": "dining"})["fields"]["receipt_kind"]["checked"] is False
    with pytest.raises(ValueError, match="exactly the critical fields"):  # /2 has no upgrade: the kind must be there.
        Answers.model_validate({**old, "format": "home-manager-answers/2"})
    with pytest.raises(ValueError, match="Receipt kind must be one of: fuel, dining, grocery, general"):
        Answers.model_validate({**receipt_answers().model_dump(), "fields": {**receipt_answers().model_dump()["fields"],
                                                                              "receipt_kind": {"value": "cafe", "state": "fixed"}}})
    kinded = receipt_answers(receipt_kind="fixed")
    kinded.fields["receipt_kind"].value = "dining"
    assert grade(kinded, {"receipt_kind": "general"})["fields"]["receipt_kind"]["error"] == "wrong_value"
    assert grade(kinded, {"receipt_kind": "dining"})["fields"]["receipt_kind"]["correct"] is True

def test_arithmetic_checks_the_models_own_numbers():
    receipt = {"subtotal_minor": 2000, "tax_minor": 200, "tip_minor": None, "total_minor": 2200, "items": [{"line_total_minor": 1200}, {"line_total_minor": 800}]}
    assert arithmetic("receipt", receipt) is True
    assert arithmetic("receipt", {**receipt, "total_minor": 2300}) is False
    assert arithmetic("receipt", {**receipt, "items": [{"line_total_minor": 1200}]}) is False
    assert arithmetic("receipt", {"total_minor": 600, "items": []}) is None  # A total alone: nothing to add up.
    # CR1-7: a summary charge is printed outside the subtotal and added to the total, an order discount comes off whichever the print says (as the app checks it).
    charged = {"subtotal_minor": 1000, "tax_minor": None, "tip_minor": None, "total_minor": 1500, "items": [{"line_total_minor": 1000}, {"line_total_minor": 500, "details": {"summary_charge": {}}}]}
    assert arithmetic("receipt", charged) is True
    assert arithmetic("receipt", {**charged, "total_minor": 1000}) is False and arithmetic("receipt", {**charged, "subtotal_minor": 1500}) is False
    assert arithmetic("receipt", {**charged, "items": [{"line_total_minor": 1000}, {"line_total_minor": 500}]}) is False  # Unmarked, the 500 is a line of the subtotal.
    assert arithmetic("receipt", {**charged, "discount_minor": 300, "total_minor": 1200}) is True  # 1000 + 500 - 300, the discount printed after the subtotal.
    inside = {**charged, "discount_minor": 300, "items": [{"line_total_minor": 1300}, {"line_total_minor": 500, "details": {"summary_charge": {}}}]}
    assert arithmetic("receipt", inside) is True  # The subtotal already has it off: the lines (1300) less it make 1000, and 1000 + 500 = 1500.
    assert arithmetic("receipt", {**inside, "total_minor": 1200}) is False
    bank = {"opening_balance_minor": 1000, "closing_balance_minor": 1500, "transactions": [{"amount_minor": -500}, {"amount_minor": 1000}]}
    assert arithmetic("bank_statement", bank) is True and arithmetic("bank_statement", {**bank, "closing_balance_minor": 1400}) is False
    card = {"previous_balance_minor": 1000, "statement_balance_minor": 1300, "transactions": [{"amount_minor": -1300}, {"amount_minor": 1000}]}
    assert arithmetic("credit_card_statement", card) is True  # Charges (negative) add to what is owed.
    stub = {"gross_pay_minor": 1000, "net_pay_minor": 700, "lines": [{"line_group": "earnings", "current_minor": 1000},
                                                                      {"line_group": "tax", "current_minor": 200}, {"line_group": "pre_tax", "current_minor": 100},
                                                                      {"line_group": "employer_paid", "current_minor": 50}]}
    assert arithmetic("paystub", stub) is True and arithmetic("paystub", {**stub, "net_pay_minor": 650}) is False
    # A bill's lines make up its new charges; a past-due balance is in the amount due, not in them.
    phone = {"total_minor": 1500, "amount_due_minor": 2000, "items": [{"line_total_minor": 1000}, {"line_total_minor": 500}]}
    assert arithmetic("bill", phone) is True and arithmetic("bill", {**phone, "total_minor": 2000}) is False


def test_table_reader_counts_exact_rows_and_reconciliation_and_never_values():
    def statement(kind, opening, closing, rows, state="correct"):
        names = ("previous_balance_minor", "statement_balance_minor") if kind == "credit_card_statement" else ("opening_balance_minor", "closing_balance_minor")
        fields = {name: {"value": None, "state": "correct"} for name in CRITICAL_FIELDS[kind]}
        fields.update({names[0]: {"value": opening, "state": state}, names[1]: {"value": closing, "state": state}})
        return Answers(document_type=kind, fields=fields, rows=[{"posted_date": day, "description": "X", "amount_minor": amount} for day, amount in rows],
                       rows_state="correct", rows_complete=True)

    def read(*rows, dropped=0):
        return Rebuild(True, rows=[{"posted_date": day, "amount_minor": amount} for day, amount in rows], dropped=dropped)

    bank = statement("bank_statement", 1000, 1300, [("2026-10-01", -200), ("2026-10-01", -200), ("2026-10-02", 700)])
    assert table_reader(bank, read(("2026-10-01", -200), ("2026-10-01", -200), ("2026-10-02", 700))) == {
        "rows": 3, "recorded": 3, "exact": 3, "reconciled": True, "dropped": 0, "unplaced": None, "failed": False}
    # A repeated row counts once each; a wrong direction, a wrong date and an extra row are not exact; recorded rows still decide reconciliation.
    wrong = table_reader(bank, read(("2026-10-01", -200), ("2026-10-02", -700), ("2026-10-03", 700), ("2026-10-03", 5), dropped=2), unplaced=1)
    assert (wrong["recorded"], wrong["exact"], wrong["reconciled"], wrong["dropped"], wrong["unplaced"]) == (4, 1, False, 2, 1)
    # A card statement's charges are negative and add to what is owed.
    card = statement("credit_card_statement", 1000, 1500, [("2026-10-01", -700), ("2026-10-02", 200)])
    assert table_reader(card, read(("2026-10-01", -700), ("2026-10-02", 200)))["reconciled"] is True
    assert table_reader(card, read(("2026-10-01", 700), ("2026-10-02", 200)))["reconciled"] is False
    # Balances nobody checked cannot be reconciled; a reader that raised recorded nothing.
    assert table_reader(statement("bank_statement", None, None, [("2026-10-01", 1)], "unchecked"), read(("2026-10-01", 1)))["reconciled"] is None
    assert table_reader(bank, None, failed=True) == {"rows": 3, "recorded": 0, "exact": 0, "reconciled": False, "dropped": 0, "unplaced": None, "failed": True}


def test_every_failure_gets_one_kind():
    def attempt(status="succeeded", category=None, finish="stop", budget=8192):
        return {"status": status, "error_category": category, "finish_reason": finish, "follow_up": False, "params": {"max_tokens": budget}}

    cases = [("The model server stopped responding while switching models.", [], "load_fail"),
             ("Local model server returned HTTP 500. The server reported insufficient memory.", [attempt("failed", "http_500")], "out_of_memory"),
             ("Local model server returned HTTP 400. The server reported a context limit.", [attempt("failed", "http_400")], "context_limit"),
             ("Local model request timed out", [attempt("failed", "timeout")], "model_timeout"),
             ("Local model connection failed", [attempt("failed", "connection")], "model_connection"),
             ("Local model server returned HTTP 503.", [attempt("failed", "http_503")], "model_http"),
             ("Local model returned an invalid completion stream.", [attempt("failed", "invalid_stream")], "model_stream"),
             ("Extraction output failed validation: field: json_invalid.", [attempt(finish="length")], "truncated"),
             ("Extraction output failed validation: field: json_invalid. Nothing was published.", [attempt()], "parse_fail"),
             ("Extraction output failed validation: total.value: missing.", [attempt()], "schema_fail"),
             ("Model output did not match the full-text schema. No result was published.", [attempt()], "schema_fail"),
             ("Extraction failed validation: total: the amount is not printed in its cited evidence.", [attempt(), attempt()], "validator_fail"),
             ("The model's final response was incomplete or truncated; it did not return JSON even with a larger output budget.",
              [attempt("failed", "invalid_or_truncated_output", "length"), attempt("failed", "invalid_or_truncated_output", "length", 16384)], "truncated"),
             # A rescue call that ran out after the budget retry: the reading rewrites the error, the last attempt still shows it (P13).
             ("Model output did not contain valid full text after a text-only retry.",
              [attempt(), attempt("failed", "invalid_or_truncated_output", "length"), attempt("failed", "invalid_or_truncated_output", "length", 16384)],
              "truncated"),
             # A stream that ended for another reason, at the first budget, is not a truncation.
             ("Model response was incomplete or truncated; no extraction was published.", [attempt("failed", "invalid_or_truncated_output", "other")],
              "other"),
             ("Something else.", [attempt()], "other")]
    assert {kind for *_, kind in cases} == set(FAILURE_KINDS)
    for error, attempts, kind in cases:
        assert failure_kind(error, attempts) == kind, error


# Local-only guard --------------------------------------------------------------------------------------------------

def test_the_guard_refuses_remote_servers_the_gpu_relay_and_role_aliases(monkeypatch):
    for url in ("http://192.168.1.5:1234/v1", "http://100.64.1.2:1234/v1", "https://127.0.0.1:1234/v1", "http://127.0.0.1:8766/v1"):
        with pytest.raises(GuardError):
            check_server(url, probe=False)
    with pytest.raises(GuardError, match="not a model ID"):
        check_server("http://127.0.0.1:1234/v1", ["home-manager/reasoning"], probe=False)
    monkeypatch.setattr("evals.guard.get_json", lambda config, path: {"managed_by": "home-manager-gpu-host"})
    with pytest.raises(GuardError, match="relay"):
        check_server("http://127.0.0.1:9000/v1", ["some-model"])
    monkeypatch.setattr("evals.guard.get_json", lambda config, path: {"models": []})
    assert check_server("http://127.0.0.1:9000/v1", ["some-model"]) == "http://127.0.0.1:9000/v1"


def test_the_network_guard_allows_only_loopback():
    _hook("socket.connect", (None, ("127.0.0.1", 1234)))
    _hook("socket.getaddrinfo", ("localhost", 1234, 0, 0, 0, 0))
    with pytest.raises(GuardError):
        _hook("socket.connect", (None, ("93.184.216.34", 443)))
    with pytest.raises(GuardError):
        _hook("socket.getaddrinfo", ("api.example.com", 443, 0, 0, 0, 0))
    # Installed for real in a child process: the web is unreachable, loopback is not.
    script = ("import socket\nfrom evals.guard import install_network_guard, GuardError\ninstall_network_guard()\n"
              "try:\n    socket.create_connection(('example.com', 443), timeout=2)\nexcept GuardError:\n    print('refused')\n")
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=ROOT, timeout=60)
    assert result.stdout.strip() == "refused", result.stderr


# Intake ------------------------------------------------------------------------------------------------------------

def donation_bundle(manager, receipt_id, tmp_path):
    donations = manager.donations()
    check = donations.start("receipt", receipt_id)
    rows = [{"description": row["description"]["input"], "line_total_minor": row["line_total_minor"]["input"]} for row in check["rows"]]
    fields = {field["name"]: {"text": field["input"] or None, "state": "correct"} for field in check["fields"]}
    fields["merchant"] = {"text": "Local Test Cafe Inc", "state": "fixed"}
    donations.save(check["id"], fields, rows=rows, rows_state="correct", rows_complete=True, finish=True)
    exported = donations.export([check["id"]], donor="d07")
    path = tmp_path / exported["name"]
    path.write_bytes(donations.bundle_file(exported["name"]).read_bytes())
    return path


class AlwaysTest(random.Random):
    def random(self):
        return 0.0


def test_intake_takes_a_bundle_once_admits_tunes_and_withdraws(extracted, tmp_path):  # noqa: F811
    manager, receipt_id = extracted
    bundle = donation_bundle(manager, receipt_id, tmp_path)
    corpus = Corpus.create(tmp_path / "corpus")
    [case_id] = intake.add(corpus, bundle, rng=AlwaysTest())
    case = corpus.case(case_id)
    assert (case.info.donor, case.info.status, case.info.split, case.info.document_type) == ("d07", "pending", "test", "receipt")
    assert case.original.read_bytes().startswith(b"\x89PNG") and case.answers().fields["merchant"].value == "Local Test Cafe Inc"
    assert corpus.cases() == [] and len(corpus.cases(("pending",))) == 1
    with pytest.raises(ValueError, match="already taken in"):
        intake.add(corpus, bundle)
    intake.admit(corpus, case_id)
    assert [case.id for case in corpus.cases(split="test")] == [case_id]
    intake.tuned(corpus, case_id)
    assert corpus.case(case_id).info.split == "dev" and corpus.case(case_id).info.used_for_tuning
    assert intake.withdraw(corpus, "d07") == 1
    assert corpus.cases(("pending", "admitted", "dropped")) == [] and "d07" in corpus.manifest()["withdrawn"]


def labelled_bundle(tmp_path, local_model):
    """One bundle holding a check built from a review and one checked by hand, on a synthetic library: its path."""
    from donation_fixtures import confirm, record_receipt
    from home_manager.app.manager import Manager
    from home_manager.library.scanner import ScanLimits
    manager = Manager(tmp_path / "control", ScanLimits(stability_seconds=0))
    try:
        manager.configure(str(tmp_path / "managed"))
        built = record_receipt(manager, local_model)
        confirm(manager, "receipt", built["record_id"])
        built_check = manager.donations().donate("receipt", built["record_id"])
        by_hand = record_receipt(manager, local_model, name="by-hand.png", merchant="HAND CAFE")
        draft = manager.donations().start("receipt", by_hand["record_id"])
        fields = {field["name"]: {"text": field["input"] or None, "state": "correct"} for field in draft["fields"]}
        rows = [{"description": row["description"]["input"], "line_total_minor": row["line_total_minor"]["input"]} for row in draft["rows"]]
        manager.donations().save(draft["id"], fields, rows=rows, rows_state="correct", rows_complete=True, finish=True)
        exported = manager.donations().export([built_check["id"], draft["id"]], donor="d07")
        path = tmp_path / exported["name"]
        path.write_bytes(manager.donations().bundle_file(exported["name"]).read_bytes())
        return path
    finally:
        manager.close()


def test_sc12_a_bundle_labels_how_each_case_was_answered_and_intake_lists_it(tmp_path, local_model, capsys):
    bundle = labelled_bundle(tmp_path, local_model)
    with zipfile.ZipFile(bundle) as opened:
        cases = json.loads(opened.read("manifest.json"))["cases"]
    assert [case["answers_from"] for case in cases] == ["review", "check"]
    corpus = Corpus.create(tmp_path / "corpus")
    created = intake.add(corpus, bundle, rng=AlwaysTest())
    assert [corpus.case(case_id).info.answers_from for case_id in created] == ["review", "check"]
    for case_id in created:  # Stored in case.json, so it survives a reload.
        assert json.loads((corpus.case(case_id).folder / "case.json").read_text(encoding="utf-8"))["answers_from"] in ("review", "check")
    assert intake.main(["list", str(tmp_path / "corpus"), "--status", "pending"]) == 0
    printed = {line.split()[0]: line.split()[5:7] for line in capsys.readouterr().out.splitlines()}  # The list is in case ID order.
    assert printed == {case_id: [corpus.case(case_id).info.source_kind, corpus.case(case_id).info.answers_from] for case_id in created}
    assert sorted(label for _, label in printed.values()) == ["check", "review"]


def test_sc12_an_older_bundle_without_answers_from_intakes_as_check(tmp_path, local_model):
    bundle = labelled_bundle(tmp_path, local_model)
    older = tmp_path / "older.zip"
    with zipfile.ZipFile(bundle) as source, zipfile.ZipFile(older, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "manifest.json":
                manifest = json.loads(data)
                for case in manifest["cases"]:
                    del case["answers_from"]
                data = json.dumps(manifest).encode()
            target.writestr(name, data)
    corpus = Corpus.create(tmp_path / "corpus")
    created = intake.add(corpus, older, rng=AlwaysTest())
    assert [corpus.case(case_id).info.answers_from for case_id in created] == ["check", "check"]
    for case_id in created:  # A case.json written before the label existed still loads.
        path = corpus.case(case_id).folder / "case.json"
        info = json.loads(path.read_text(encoding="utf-8"))
        del info["answers_from"]
        path.write_text(json.dumps(info), encoding="utf-8")
        assert corpus.case(case_id).info.answers_from == "check"
    liar = tmp_path / "liar.zip"
    with zipfile.ZipFile(bundle) as source, zipfile.ZipFile(liar, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "manifest.json":
                manifest = json.loads(data)
                manifest["bundle_id"], manifest["cases"][0]["answers_from"] = "other-bundle", "psychic"
                data = json.dumps(manifest).encode()
            target.writestr(name, data)
    with pytest.raises(ValueError, match="answers_from"):
        intake.add(Corpus.create(tmp_path / "second"), liar, rng=AlwaysTest())


def test_intake_refuses_unsafe_or_foreign_bundles(tmp_path):
    corpus = Corpus.create(tmp_path / "corpus")
    unsafe = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(unsafe, "w") as bundle:
        bundle.writestr("manifest.json", json.dumps({"format": "home-manager-donation/1", "bundle_id": "x", "cases": []}))
        bundle.writestr("../escape.txt", "x")
    with pytest.raises(ValueError, match="unsafe path"):
        intake.add(corpus, unsafe, donor="d01")
    foreign = tmp_path / "foreign.zip"
    with zipfile.ZipFile(foreign, "w") as bundle:
        bundle.writestr("manifest.json", json.dumps({"format": "something-else"}))
    with pytest.raises(ValueError, match="not a Home Manager donation"):
        intake.add(corpus, foreign, donor="d01")
    assert intake.main(["list", str(tmp_path / "not-a-corpus")]) == 1


# A full run ---------------------------------------------------------------------------------------------------------

def config_for(local_model):
    return {"base_url": local_model["config"].base_url, "timeout_seconds": 60,
            "candidates": [{"name": "synthetic", "vision": "synthetic-vision", "reasoning": "synthetic-reasoning"}]}


def scripted(summary):
    return [vision_answer("\n".join(RECEIPT)), classification(), summary, identity(), receipt_items(), DESCRIBE, {"rewards": []}]


def test_a_run_reads_each_case_through_the_real_pipeline_grades_it_and_reports_regressions(extracted, local_model, tmp_path):  # noqa: F811
    manager, receipt_id = extracted
    bundle = donation_bundle(manager, receipt_id, tmp_path)
    corpus = Corpus.create(tmp_path / "corpus")
    [case_id] = intake.add(corpus, bundle, rng=AlwaysTest())
    intake.admit(corpus, case_id)
    local_model["outputs"] = scripted(receipt_summary())
    first = run(corpus, config_for(local_model), network_guard=False, echo=lambda _: None, keep_outputs=True)
    [line] = [json.loads(text) for text in (first / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert line["status"] == "ok" and line["type_correct"] is True, line
    assert line["grades"]["document"] == {"checked_fields": 8, "fully_checked": True, "perfect": True}  # The receipt's kind is checked too.
    assert line["details"]["reading"]["model_calls"] >= 1 and line["details"]["extraction"]["model_calls"] == 6
    # Every model attempt is counted per stage; nothing needed a correction turn.
    assert line["details"]["attempts"] == {"transcription": {"calls": 1, "follow_ups": 0, "failed": 0, "truncated": 0},
                                           "extraction": {"calls": 6, "follow_ups": 0, "failed": 0, "truncated": 0}}
    assert line["details"]["first_try_valid"] is True and line["grades"]["arithmetic"] is True
    # The reading kept each checked item on its own printed line (docs/evals.md "Receipt items on their printed row").
    assert line["details"]["receipt_rows"] == {"items": 3, "on_row": 3, "split_rows": 0, "amount_only": 0, "amount_missing": 0, "whole": 1, "failed": False}
    assert json.loads((first / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]["receipt_rows"] == {"suppressed": True}  # Too few.
    assert "3 of 3 items (100.0%) read with their price on the same line" in (first / "report.md").read_text(encoding="utf-8")
    # --keep-outputs: each answer's text, in a private file of its own.
    [kept] = [json.loads(text) for text in (first / "outputs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert kept["case_id"] == case_id and [attempt["task"] for attempt in kept["attempts"]] == ["transcription"] + ["extraction"] * 6
    assert json.loads(kept["attempts"][0]["text"]) == vision_answer("\n".join(RECEIPT))
    report = (first / "report.md").read_text(encoding="utf-8")
    assert "## Leaderboard" in report and "| synthetic | 1 of 1 | 100.0% | 0 of 8 | 3 of 3 | 1 of 1 |" in report
    assert "**synthetic is the only candidate that passes the gate.**" in report
    summary = json.loads((first / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert summary["documents"] == {"fully_checked": 1, "perfect": 1} and summary["status"] == {"ok": 1}
    assert summary["fields"]["receipt"]["total_minor"] == {"suppressed": True}  # One case is too few to report.
    assert "| receipt | total_minor | 0 of 1 |" in (first / "report.md").read_text(encoding="utf-8")
    shared = json.loads((first / "summary.json").read_text(encoding="utf-8"))
    assert shared["sampling"] == {"temperature": 0.1, "seed": None, "schema_enforced": True}
    # The next run misses the tip: the case fails and the report names it as newly failing. It also sets a seed.
    local_model["outputs"] = scripted(receipt_summary(tip=MISSING))
    requests_before = len(local_model["requests"])
    second = run(corpus, {**config_for(local_model), "sampling": {"temperature": 0.0, "seed": 7}}, network_guard=False, echo=lambda _: None)
    sent = [request for request in local_model["requests"][requests_before:] if "messages" in request]
    assert sent and all((request["temperature"], request["seed"]) == (0.0, 7) for request in sent)
    assert json.loads((second / "run.json").read_text(encoding="utf-8"))["sampling"] == {"temperature": 0.0, "seed": 7, "schema_enforced": True}
    assert "Sampling: temperature 0.0, seed 7, schema enforced." in (second / "report.md").read_text(encoding="utf-8")
    [line] = [json.loads(text) for text in (second / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert line["grades"]["fields"]["tip_minor"]["error"] == "missing" and line["grades"]["document"]["perfect"] is False
    summary = json.loads((second / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert summary["regressions"] == {"newly_failing": [case_id], "newly_passing": []}
    report = (second / "report.md").read_text(encoding="utf-8")
    assert f"newly failing {case_id}" in report and "tip_minor | 1 of 1" in report
    assert not (second / "outputs.jsonl").exists()  # Only kept when asked for.
    # An invented total fails the app's evidence check twice: a validator failure after one correction turn.
    invented = receipt_summary(total={"value": "26.00", "status": "proposed", "evidence": [{"line_id": "line-7", "quote": "Total 25.00"}]})
    local_model["outputs"] = [vision_answer("\n".join(RECEIPT)), classification(), invented, invented]
    third = run(corpus, config_for(local_model), network_guard=False, echo=lambda _: None)
    [line] = [json.loads(text) for text in (third / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert line["status"] == "extract_failed" and line["details"]["failure"] == "validator_fail" and line["details"]["first_try_valid"] is False
    assert line["details"]["attempts"]["extraction"] == {"calls": 3, "follow_ups": 1, "failed": 0, "truncated": 0}
    summary = json.loads((third / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert summary["failures"] == {"validator_fail": 1} and summary["first_try"] == {"valid": 0, "of": 1}
    assert summary["attempts"] == {"calls": 4, "follow_ups": 1, "truncated": 0} and summary["mean_score"] == 0.0
    assert "synthetic is excluded: valid answers 0.0% < 99%" in (third / "report.md").read_text(encoding="utf-8")


def test_a_dry_run_checks_everything_and_writes_nothing(tmp_path, local_model):
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    said = []
    assert run(corpus, config_for(local_model), repeat=3, network_guard=False, echo=said.append, dry_run=True) is None
    assert said[0].startswith("Dry run: 68 test cases x 1 candidates x 3 repeats = 204 documents.")
    assert local_model["requests"] == [] and not (corpus.root / "results").exists()
    said.clear()
    run(corpus, config_for(local_model), network_guard=False, echo=said.append, dry_run=True, compare_schema=True)
    assert said[0].startswith("Dry run: 68 test cases x 2 candidates") and said[2].startswith("  synthetic@no-schema:")


def test_a_model_that_cannot_load_is_one_load_failure_per_case(tmp_path, local_model, monkeypatch):
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    chosen = [case.id for case in corpus.cases()[:2]]

    def out_of_memory(config, work):
        raise ValueError("Local model server returned HTTP 500. The server reported insufficient memory.")

    monkeypatch.setattr("evals.run.ensure_loaded", out_of_memory)
    folder = run(corpus, config_for(local_model), case_ids=chosen, repeat=2, network_guard=False, echo=lambda _: None)
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [line["status"] for line in lines] == ["load_fail"] * 4 and local_model["requests"] == []
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert summary["status"] == {"load_fail": 4} and summary["failures"] == {"load_fail": 4}


def test_a_run_refuses_tuned_test_cases_and_an_empty_split(tmp_path, local_model):
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    case = corpus.cases()[0]
    case.info.used_for_tuning = True
    case.save()
    with pytest.raises(ValueError, match="used to tune"):
        run(corpus, config_for(local_model), network_guard=False, echo=lambda _: None)
    with pytest.raises(ValueError, match="No admitted dev cases"):
        run(corpus, config_for(local_model), split="dev", network_guard=False, echo=lambda _: None)
    missing = config_for(local_model)
    missing["candidates"][0]["reasoning"] = "not-downloaded"
    with pytest.raises(ValueError, match="not-downloaded: The server is running but does not list"):
        run(corpus, missing, network_guard=False, echo=lambda _: None)
    assert not (corpus.root / "results").exists()


def test_the_synthetic_corpus_and_the_example_config_are_valid(tmp_path):
    created = create_synthetic(tmp_path / "synthetic")
    corpus = Corpus(tmp_path / "synthetic")
    cases = corpus.cases(split="test")
    assert len(created) == len(set(created)) == len(cases) == 68
    assert {kind: sum(case.info.document_type == kind for case in cases) for kind in ROWS} == {
        "receipt": 27, "bank_statement": 9, "credit_card_statement": 6, "paystub": 12, "bill": 10, "investment_statement": 4}
    assert {tag for case in cases for tag in case.info.tags} == set(TAGS)  # Every edge is tested at least once.
    assert all(case.answers().rows_complete for case in cases)
    assert {case.original.suffix for case in cases} == {".png", ".pdf"} and max(case.info.pages for case in cases) >= 6
    assert create_synthetic(tmp_path / "again") == created  # The same seed makes the same corpus.
    config = load_config(ROOT / "evals" / "models.toml")
    assert config["base_url"] == "http://127.0.0.1:1234/v1" and config["candidates"][0]["name"] == "baseline"
    assert config["sampling"] == {}  # The example measures the app's own sampling.
    custom = tmp_path / "models.toml"
    custom.write_text('[sampling]\ntemperature = 0.0\nseed = 1234\nschema_enforced = false\n[[candidate]]\nvision = "v"\nreasoning = "r"\n', encoding="utf-8")
    assert load_config(custom)["sampling"] == {"temperature": 0.0, "seed": 1234, "schema_enforced": False}
    custom.write_text('[sampling]\ntemperature = 5\n[[candidate]]\nvision = "v"\nreasoning = "r"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(custom)


# Taken again when answers format /2 gave every receipt its kind (evals/synthetic.py SHOP_KINDS): only the receipts' answers changed.
EXISTING_DOCUMENTS = "cc95a4f955103f2e0e9ce6e4016a099a8c5056b20dcc2a2ae46aa63b81c2d81e"  # sha256 of the 44 documents of the corpus before the aligned statements.
BEFORE_PAY_STUBS = "b7b7cfe67c724e2aded1987c5ace3c7158bdde0e3534b34156c2d8cee67cbfde"  # sha256 of the 48 documents before the aligned pay stubs.
BEFORE_BILLS = "7116b272cdb8bb3e7837d0e7a8ef332d348d96f85d919282af736aeaa383bbf5"  # sha256 of the 53 documents before the aligned bills.
BEFORE_RECEIPTS = "16734f8b822ba46aefa9758f43c23f37eb8b544888c04ccead1cf21f3d7c21d8"  # sha256 of the 59 documents before the aligned receipts and invoices.
BEFORE_INVESTMENTS = "400a37b8ec891bbd7edf3cb0f5a3f8e375744b6fc81b214b6593daed67ff3b34"  # sha256 of the 64 documents before the aligned investment statements.


def test_table_engine_aligned_statements_are_added_after_the_existing_documents_and_change_none_of_them(tmp_path):
    """FR-34 / SC-20: the existing 44 cases keep their ids and answers; four text-PDF statements in aligned columns follow them."""
    everything = documents()
    keys = ("document_type", "lines", "fields", "rows", "tags", "source", "faded")
    assert hashlib.sha256(json.dumps([{key: document[key] for key in keys} for document in everything[:44]], sort_keys=True).encode()).hexdigest() == EXISTING_DOCUMENTS
    added = everything[44:48]
    assert [document["document_type"] for document in added] == ["bank_statement"] * 3 + ["credit_card_statement"]
    assert all(document["tags"] == ["aligned"] and document["source"] == "pdf" and document["layout"] for document in added)
    # What the four print: the Wells Fargo-style two-line heading and daily balances, day-first dates, wrapped descriptions over two pages, sections.
    texts = ["\n".join(document["lines"]) for document in added]
    assert all(word in texts[0] for word in ("Deposits/", "Additions", "Withdrawals/", "Subtractions", "Ending daily", "Daily ending balance"))
    assert any(int(row["posted_date"][8:10]) > 12 for row in added[1]["rows"]) and "/" in texts[1] and re.search(r"\b1[3-9]/\d\d/\d{4}\b|\b2\d/\d\d/\d{4}\b|\b3[01]/\d\d/\d{4}\b", texts[1])
    assert len(added[2]["layout"]) == 2 and max(len(row["description"].split()) for row in added[2]["rows"]) >= 5
    assert any(title in texts[3] for title in ("Payments and Credits", "Payments", "Credits and Refunds")) and any(title in texts[3] for title in ("Purchases", "Charges and Interest"))
    created = create_synthetic(tmp_path / "synthetic")
    assert len(created) == 68 and all(len(identifier) == 16 for identifier in created)
    corpus = Corpus(tmp_path / "synthetic")
    aligned = [case for case in corpus.cases() if "aligned" in case.info.tags and case.info.document_type in ("bank_statement", "credit_card_statement")]
    assert len(aligned) == 4 and all(case.info.source_kind == "native_pdf" and case.original.read_bytes().startswith(b"%PDF") for case in aligned)
    assert all(case.answers().rows_complete and case.answers().document_type in ("bank_statement", "credit_card_statement") for case in aligned)


def test_pay_stub_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them(tmp_path):
    """FR-71 / SC-68: the existing 48 cases keep their ids and answers; five text-PDF pay stub files in aligned columns follow them, from the layout
    generator's inputs, and the three-stub file carries one answer file per stub."""
    everything = documents()
    keys = ("document_type", "lines", "fields", "rows", "tags", "source", "faded")
    assert hashlib.sha256(json.dumps([{key: document[key] for key in keys} for document in everything[:48]], sort_keys=True).encode()).hexdigest() == BEFORE_PAY_STUBS
    added = everything[48:53]
    assert len(everything) == 68 and [document["document_type"] for document in added] == ["paystub"] * 5
    assert all(document["tags"] == ["aligned"] and document["source"] == "pdf" and document["layout"] for document in added)
    texts = ["\n".join(document["lines"]) for document in added]
    assert all(word in texts[0] for word in ("Hours", "Rate")) and re.search(r"YTD|Year to", texts[0]) and re.search(r"YTD|Year to", texts[3])
    assert "\nThis\nYear to\n" in texts[3] and "\nPeriod\nDate\n" in texts[3]  # Headings over two lines.
    assert not any("Current" in line or "This Period" in line for line in added[1]["lines"])  # Stacked sections with no headings.
    assert any(line in ("Gross Pay", "Taxes", "Deductions", "Net Pay") for line in added[2]["lines"])  # The summary box.
    assert any(row["current_minor"] is None and row["ytd_minor"] for row in added[3]["rows"])  # A year-to-date-only row.
    assert [len(document["stubs"] or []) for document in added] == [0, 0, 0, 0, 3] and len({stub["fields"]["pay_date"] for stub in added[4]["stubs"]}) == 3
    assert added[4]["stubs"][0]["fields"] == added[4]["fields"] and added[4]["stubs"][0]["rows"] == added[4]["rows"]
    created = create_synthetic(tmp_path / "synthetic")
    corpus = Corpus(tmp_path / "synthetic")
    stubs = [case for case in corpus.cases() if "aligned" in case.info.tags and case.info.document_type == "paystub"]
    assert len(created) == 68 and len(stubs) == 5 and all(case.info.source_kind == "native_pdf" and case.answers().rows_complete for case in stubs)
    assert sorted(len(case.stubs()) for case in stubs) == [1, 1, 1, 1, 3]
    assert all(len(case.stubs()) == 1 for case in corpus.cases() if case not in stubs and case.info.document_type not in ("bill", "investment_statement") or case.info.source_kind == "scan")  # Every other case, one-stub pay stubs included, is its own stub; the bill and investment files have their own pins.
    three = next(case for case in stubs if len(case.stubs()) == 3)
    assert three.stubs()[0] == three.answers() and (three.folder / "stubs.json").is_file()
    assert [(case.folder / "stubs.json").exists() for case in corpus.cases() if case.info.document_type not in ("bill", "investment_statement")].count(True) == 1


def test_bill_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them(tmp_path):
    """FR-124 / SC-124: the existing 53 cases keep their ids and answers; five text-PDF bill files in aligned columns follow them, from the layout
    generator's inputs, and the three-bill file carries one answer file per bill."""
    everything = documents()
    keys = ("document_type", "lines", "fields", "rows", "tags", "source", "faded")
    assert hashlib.sha256(json.dumps([{key: document[key] for key in keys} for document in everything[:53]], sort_keys=True).encode()).hexdigest() == BEFORE_BILLS
    added = everything[53:58]  # The sixth bill file (specs/bill-total-and-account-holder) follows them.
    assert len(everything) == 68 and [document["document_type"] for document in added] == ["bill"] * 5
    assert all(document["tags"] == ["aligned"] and document["source"] == "pdf" and document["layout"] for document in added)
    texts = ["\n".join(document["lines"]) for document in added]
    assert all(word in texts[0] for word in ("Usage", "Rate", "Charge", "Account Summary")) and any(row["line_total_minor"] < 0 for row in added[1]["rows"])
    assert [row["line_holder"] is not None for row in added[1]["rows"]].count(True) == 4  # The phone bill's holder sections.
    assert any(line.startswith("Total for ") for line in added[1]["lines"]) and any(word in texts[2] for word in ("Previous Balance", "Balance Forward", "Last Bill"))
    assert [len(document["layout"]) for document in added] == [1, 1, 1, 2, 3] and "Return this portion with your payment" in added[3]["lines"]
    assert [len(document["stubs"] or []) for document in added] == [0, 0, 0, 0, 3] and len({bill["fields"]["due_date"] for bill in added[4]["stubs"]}) == 3
    assert added[4]["stubs"][0]["fields"] == added[4]["fields"] and added[4]["stubs"][0]["rows"] == added[4]["rows"]
    assert all(sum(row["line_total_minor"] for row in bill["rows"]) == bill["fields"]["total_minor"] for document in added for bill in document["stubs"] or [document])
    created = create_synthetic(tmp_path / "synthetic")
    corpus = Corpus(tmp_path / "synthetic")
    bills = [corpus.case(case_id) for case_id in created[53:59]]  # The bill generator's six; the two invoice files that close the corpus are bills too (FR-175).
    assert len(created) == 68 and all(case.info.document_type == "bill" and "aligned" in case.info.tags for case in bills)
    assert all(case.info.source_kind == "native_pdf" and case.answers().rows_complete for case in bills)
    assert sorted(len(case.stubs()) for case in bills) == [1, 1, 1, 1, 1, 3]
    assert [case.info.source_kind for case in corpus.cases() if case.info.document_type == "bill" and case not in bills and case.id not in created[59:64]] == ["scan", "scan"]  # The image bills stay.
    assert [(case.folder / "stubs.json").exists() for case in bills].count(True) == 1
    assert [aligned_bill(index, **choices)["lines"] for index, choices in BILL_FILES] == [document["lines"] for document in added]  # The same seed makes the same files.


def test_every_synthetic_answer_is_printed_and_adds_up():
    """A perfect reader could give exactly these answers: every amount is on the page, and they add up as the app checks."""
    for document in documents():
        kind, text = document["document_type"], "\n".join(document["lines"])
        exponent = EXPONENTS[document["fields"]["currency"]]
        key, _ = ROWS[kind]
        amounts = [value for name, value in document["fields"].items() if name.endswith("_minor") and value is not None]
        amounts += [row[name] for row in document["rows"] for name in row if name.endswith("_minor") and row[name] is not None]
        missing = [value for value in amounts if money(abs(value), exponent) not in text]
        assert not missing, (document["lines"][0], missing)
        assert document["fields"]["currency"] in text
        rows = [{**row, "details": {"summary_charge": {}}} if number in document["charges"] else row for number, row in enumerate(document["rows"])]  # The app marks a charge so.
        record = {**document["fields"], key: rows}
        expected = None if "no_items" in document["tags"] or kind == "investment_statement" else True  # An investment statement's sums are tested with its own cases (accrued interest is no holding).
        assert arithmetic(kind, record) is expected, document["lines"][0]
        Answers(document_type=kind, fields={name: {"value": value, "state": "correct"} for name, value in document["fields"].items()},
                rows=document["rows"], rows_state="correct", rows_complete=True)


# The two table readers --------------------------------------------------------------------------------------------------

def test_table_engine_and_the_old_reader_are_compared_on_text_pdf_statements(tmp_path, local_model):
    """SC-20: `evals.run.run` over the synthetic corpus's text-PDF statements reports the old reader and the engine side by side."""
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    statements = [case for case in corpus.cases() if case.info.document_type in ("bank_statement", "credit_card_statement") and case.info.source_kind == "native_pdf"]
    aligned = {case.id for case in statements if "aligned" in case.info.tags}
    assert len(statements) == 7 and len(aligned) == 4  # The four aligned ones and the three statements of flowed text.
    folder = run(corpus, config_for(local_model), case_ids=[case.id for case in statements], network_guard=False, echo=lambda _: None)
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    by_case = {line["case_id"]: line["details"]["table_readers"] for line in lines}
    assert set(by_case) == {case.id for case in statements}
    # The engine records every printed row of the four aligned statements with the right date, amount and direction, and each reconciles.
    for case in statements:
        if case.id in aligned:
            engine = by_case[case.id]["engine"]
            assert engine == {"rows": len(case.answers().rows), "recorded": len(case.answers().rows), "exact": len(case.answers().rows),
                              "reconciled": True, "dropped": 0, "unplaced": 0, "failed": False}, case.info.tags
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]["table_readers"]
    old, engine = summary["legacy"], summary["engine"]
    assert old["documents"] == engine["documents"] == 7 and old["rows"] == engine["rows"] == sum(len(case.answers().rows) for case in statements)
    assert old["reconcilable"] == engine["reconcilable"] == 7 and old["failed"] == engine["failed"] == 0
    assert old["unplaced"] is None and isinstance(engine["unplaced"], int)  # The old reader names no unplaced lines.
    # The engine is at least as good as the old reader on each metric, over the corpus and on every statement.
    assert engine["exact"] >= old["exact"] and engine["reconciled"] >= old["reconciled"]
    assert engine["exact_share"] >= old["exact_share"] and engine["reconciled_share"] >= old["reconciled_share"]
    for each in by_case.values():
        assert each["engine"]["exact"] >= each["legacy"]["exact"] and bool(each["engine"]["reconciled"]) >= bool(each["legacy"]["reconciled"])
    assert engine["exact"] >= sum(len(case.answers().rows) for case in statements if case.id in aligned) and engine["reconciled"] >= 4
    # summary.json passes the report's allowlist and holds no description, amount or date of any statement.
    text = (folder / "summary.json").read_text(encoding="utf-8")
    check_summary(json.loads(text))
    for case in statements:
        for row in case.answers().rows:
            assert row["description"] not in text and money(abs(row["amount_minor"])) not in text and row["posted_date"] not in text
    # report.md shows both readers side by side.
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "side by side (7 statements" in report
    table = [line for line in report.splitlines() if line.startswith(("| Reader |", "| Old reader |", "| Table engine |"))]
    assert len(table) == 3 and "Unplaced lines" in table[0]
    assert f"| Old reader | {old['exact']} of {old['rows']} (" in table[1] and f"| Table engine | {engine['exact']} of {engine['rows']} (" in table[2]
    assert f" | {engine['unplaced']} | {engine['dropped']} | {engine['failed']} |" in table[2] and " | n/a | " in table[1]


def test_table_engine_comparison_leaves_out_what_is_not_a_text_pdf_statement_and_counts_a_failing_reader(tmp_path, local_model, monkeypatch):
    """Receipts and statement images have no table readers to compare; a reader that raises recorded nothing, and is counted."""
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    cases = corpus.cases()
    others = [case.id for case in cases if case.info.document_type == "receipt"][:1] + [case.id for case in cases if case.info.source_kind == "scan" and case.info.document_type == "bank_statement"][:1]
    folder = run(corpus, config_for(local_model), case_ids=others, network_guard=False, echo=lambda _: None)
    assert all("table_readers" not in json.loads(text)["details"] for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines())
    assert "table_readers" not in json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert "side by side" not in (folder / "report.md").read_text(encoding="utf-8")

    def broken(*args, **kwargs):
        raise RuntimeError("injected engine fault")

    monkeypatch.setattr("evals.run.statement_tables.read", broken)
    aligned = [case.id for case in cases if "aligned" in case.info.tags and case.info.document_type in ("bank_statement", "credit_card_statement")][:3]
    folder = run(corpus, config_for(local_model), case_ids=aligned, network_guard=False, echo=lambda _: None)
    readers = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]["table_readers"]
    assert readers["engine"]["failed"] == 3 and readers["engine"]["exact"] == 0 and readers["engine"]["reconciled"] == 0 and readers["legacy"]["failed"] == 0
    assert readers["engine"]["recorded"] == 0 and readers["engine"]["rows"] == readers["legacy"]["rows"]


def test_table_engine_comparison_is_suppressed_in_the_summary_for_few_statements(tmp_path, local_model):
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    chosen = [case.id for case in corpus.cases() if "aligned" in case.info.tags and case.info.document_type in ("bank_statement", "credit_card_statement")][:2]
    folder = run(corpus, config_for(local_model), case_ids=chosen, network_guard=False, echo=lambda _: None)
    assert json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]["table_readers"] == {"suppressed": True}


# The pay engine's counts ------------------------------------------------------------------------------------------------

def stub_answers(rows, gross=None, net=None):
    fields = {name: FieldAnswer(value=None, state="unchecked") for name in CRITICAL_FIELDS["paystub"]}
    fields.update(gross_pay_minor=FieldAnswer(value=gross, state="correct" if gross is not None else "unchecked"),
                  net_pay_minor=FieldAnswer(value=net, state="correct" if net is not None else "unchecked"))
    return Answers(document_type="paystub", fields=fields, rows=[{"description": label, "line_group": group, "current_minor": current, "ytd_minor": ytd}
                                                                 for label, group, current, ytd in rows], rows_state="correct", rows_complete=True)


def test_pay_reader_counts_values_left_out_and_checks_and_never_text():
    stub = stub_answers([("Regular", "earnings", 100000, 1200000), ("Federal Tax", "tax", 20000, 240000), ("401K", "pre_tax", 5000, None)], gross=100000, net=75000)
    exact = [("regular", 100000, 1200000), ("FEDERAL  TAX", -20000, 240000), ("401k", 5000, None), ("Total Taxes", 20000, 240000)]
    assert pay_reader([stub], exact, True, unplaced=0) == {"stubs": 1, "values": 5, "exact": 5, "left_out": 0, "checkable": 1, "checks_held": 1,
                                                          "unplaced": 0, "split_right": 1, "failed": False}
    # A value the reader put in the wrong column is wrong, not left out; a row it has no cell for is left out and the stub's checks cannot hold.
    wrong = pay_reader([stub], [("Regular", 1200000, 100000), ("Federal Tax", None, None), ("401K", 5000, None)], False)
    assert (wrong["values"], wrong["exact"], wrong["left_out"], wrong["checks_held"], wrong["split_right"], wrong["unplaced"]) == (
        5, 1, 2, 0, 0, None)
    assert pay_reader([stub], [], False, failed=True) == {"stubs": 1, "values": 5, "exact": 0, "left_out": 5, "checkable": 1, "checks_held": 0,
                                                          "unplaced": None, "split_right": 0, "failed": True}
    # Two stubs print the same labels: each answer line takes the next unused row, in order.
    second = stub_answers([("Regular", "earnings", 200000, None)], gross=200000, net=200000)
    both = pay_reader([stub, second], [("Regular", 100000, 1200000), ("Federal Tax", 20000, 240000), ("401K", 5000, None), ("Regular", 200000, None)], True)
    assert (both["values"], both["exact"], both["checkable"], both["checks_held"]) == (6, 6, 2, 2)
    unchecked = stub_answers([("Regular", "earnings", 100000, None)])
    assert pay_reader([unchecked], [("Regular", 100000, None)], True)["checkable"] == 0  # Without gross and net there is nothing to add up.
    parts = [{1, 75000, 2}, {200000}]
    assert split_is_right([stub, second], parts) and not split_is_right([stub, second], parts[:1]) and not split_is_right([stub, second], [parts[1], parts[0]])
    assert split_is_right([unchecked], [{5}])  # A stub with no net pay answer only needs the right count of parts.


def test_a_pay_stub_file_is_graded_stub_by_stub_and_a_wrong_count_is_a_split_miss():
    first = stub_answers([("Regular", "earnings", 100000, None)], gross=100000, net=100000)
    second = stub_answers([("Regular", "earnings", 200000, None)], gross=200000, net=200000)

    def record(amount, guesses=()):
        return {"gross_pay_minor": amount, "net_pay_minor": amount, "lines": [{"description": "Regular", "line_group": "earnings", "current_minor": amount,
                                                                                "ytd_minor": None}], "details": {"guesses": list(guesses)}}
    good = [record(100000, [{"kind": "columns_guessed", "text": "x"}]), record(200000, [{"kind": "columns_guessed"}, {"kind": "group_guessed"}])]
    grades, each = grade_stubs([first, second], good)
    assert len(each) == 2 and grades["fields"]["gross_pay_minor"]["correct"] and grades["rows"]["matched"] == grades["rows"]["expected"] == 2
    assert guess_counts(good, each) == {"columns_guessed": {"made": 2, "right": 2}, "group_guessed": {"made": 1, "right": 1}}
    # One stub's money wrong: its guesses are wrong, the other stub's right, and the file's grades show the wrong field.
    bad = [good[0], record(250000, [{"kind": "columns_guessed"}])]
    grades, each = grade_stubs([first, second], bad)
    assert not grades["fields"]["gross_pay_minor"]["correct"] and guess_counts(bad, each) == {"columns_guessed": {"made": 2, "right": 1}}
    # Fewer records than stubs: a split miss, graded as if nothing was read, and no guess is judged.
    grades, each = grade_stubs([first, second], good[:1])
    assert each is None and not grades["fields"]["gross_pay_minor"]["correct"] and guess_counts(good[:1], each) == {}
    assert guess_counts([record(1, [{"kind": "something else"}])], grade_stubs([first], [record(1)])[1]) == {}  # Only the engine's kinds are counted.
    assert set(GUESS_KINDS) == {"headings_overruled", "columns_guessed", "group_guessed", "box_columns_guessed", "split_changed"}


def read_original(path, folder):
    """A pay stub PDF read like the app reads it, with no model: its saved reading."""
    folder.mkdir()
    worker(str(path), folder)
    complete_pdf(folder, config=None, digest=digest_file(path))
    return read_result(json.loads((folder / "result.json").read_text(encoding="utf-8")))


def scripted_pay_stubs(corpus, local_model, tmp_path, files=PAYSTUB_FILES):
    """The model double for pay stub files (the five aligned ones unless `files`, a list of (index, choices), says otherwise) in the order a run reads
    them (case id order): what test_paystub_engine_generator answers for each file from the generator's inputs, one reply per schema and stub."""
    from evals import paystub_layouts
    from test_paystub_engine_generator import Generated
    made = {}
    for index, choices in files:
        lines = aligned_paystub(index, **choices)["lines"]
        made[hashlib.sha256(("synthetic:pdf:" + "|".join(lines)).encode()).hexdigest()[:16]] = (index, choices)
    replies = {}
    for case_id in sorted(made):
        index, choices = made[case_id]
        reader = object.__new__(Generated)
        reader.evidence = read_original(corpus.case(case_id).original, tmp_path / ("read-" + case_id))
        reader.lines = evidence_lines(reader.evidence)
        reader.local_model = {"requests": []}
        reader.answer(paystub_layouts.make(PAYSTUB_SEED, index, **choices))
        for schema, found in reader.local_model["by_schema"].items():
            replies.setdefault(schema, []).extend(found)
    local_model["by_schema"] = replies
    return sorted(made)


def test_pay_stub_readers_are_compared_and_the_engine_reads_every_aligned_file_exactly(tmp_path, local_model):
    """SC-68: `evals.run.run` over the five aligned pay stub files (the model double answers from the generator's inputs) shows the pay engine alone
    (FR-96: no legacy reader); the engine records every pay value exactly, splits the three-stub file into three, sends nothing to review and guesses
    nothing wrong; summary.json holds counts only."""
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    chosen = scripted_pay_stubs(corpus, local_model, tmp_path)
    folder = run(corpus, config_for(local_model), case_ids=chosen, network_guard=False, echo=lambda _: None)
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sorted(line["case_id"] for line in lines) == chosen
    for line in lines:
        stubs = len(corpus.case(line["case_id"]).stubs())
        assert line["status"] == ("split" if stubs == 3 else "ok") and line["details"]["split_miss"] is False, line["details"]
        assert line["grades"]["document"]["perfect"] is True and case_pass(line), line["case_id"]
        engine = line["details"]["pay_readers"]["engine"]
        assert (engine["stubs"], engine["exact"], engine["left_out"], engine["checks_held"], engine["checkable"], engine["split_right"], engine["unplaced"],
                engine["to_review"], engine["failed"]) == (stubs, engine["values"], 0, stubs, stubs, 1, 0, 0, False), line["case_id"]
        assert set(line["details"]["pay_readers"]) == {"engine"}
    assert sum(line["details"]["pay_readers"]["engine"]["split_right"] for line in lines) == 5
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert set(summary["pay_readers"]) == {"engine"}
    engine = summary["pay_readers"]["engine"]
    assert engine["documents"] == 5 and engine["stubs"] == 7 and engine["values"] > 0
    assert engine["exact"] == engine["values"] and engine["left_out"] == 0 and engine["checks_held"] == engine["checkable"] == 7
    assert engine["exact_share"] == engine["checks_share"] == 1.0 and engine["to_review"] == 0 and engine["split_right"] == 5 and engine["unplaced"] == 0
    # Every guess is counted by kind and, on this corpus, right.
    assert set(summary["guesses"]) == set(GUESS_KINDS)
    assert all(each["made"] == each["right"] for each in summary["guesses"].values())
    assert summary["guesses"]["split_changed"] == {"made": 0, "right": 0}
    # summary.json passes the allowlist and holds no description, amount, date or employer of any stub; report.md shows the engine's counts and no legacy column.
    text = (folder / "summary.json").read_text(encoding="utf-8")
    check_summary(json.loads(text))
    for case_id in chosen:
        for stub in corpus.case(case_id).stubs():
            assert stub.fields["payer_or_employer"].value not in text and stub.fields["pay_date"].value not in text
            assert all(row["description"] not in text for row in stub.rows)
            assert not [value for value in (stub.fields["net_pay_minor"].value, stub.fields["gross_pay_minor"].value) if money(value) in text]
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "read by the pay engine (5 files, 7 stubs" in report and "Today's reader" not in report and "stand-in" not in report
    table = [line for line in report.splitlines() if line.startswith(("| Reader | Pay values", "| Pay engine |"))]
    assert len(table) == 2 and "Stubs sent to review" in table[0]
    assert f"| Pay engine | {engine['exact']} of {engine['values']} (" in table[1] and "| 0 of 7 | 5 of 5 | 0 | 0 |" in table[1]
    assert "Guesses the engine made:" in report


def test_guesses_are_counted_by_kind_and_are_right_when_the_values_they_chose_equal_the_answers(tmp_path, local_model):
    """FR-74: a summary box with no column headings makes the engine guess which column is taxes; the guess is counted, and right only when the stub's
    money values come out as the answers say."""
    boxed = [(index, {**dict(PAYSTUB_FILES[0][1]), "box": True, "box_heads": "none", "box_shuffled": False, "heading": "known1", "stubs": 1})
             for index in (5, 6, 7, 8)]
    corpus = Corpus.create(tmp_path / "boxed")
    rng = random.Random(1)
    written = [write_case(corpus, aligned_paystub(index, **choices), rng) for index, choices in boxed]
    assert len(set(written)) == 4
    wrong = corpus.case(sorted(written)[0])  # Its answers claim another net pay: whatever the engine chose is wrong.
    answers = wrong.answers()
    answers.fields["net_pay_minor"].value += 1
    (wrong.folder / "answers.json").write_text(answers.model_dump_json(indent=2) + "\n", encoding="utf-8")
    scripted_pay_stubs(corpus, local_model, tmp_path, boxed)
    folder = run(corpus, config_for(local_model), case_ids=sorted(written), network_guard=False, echo=lambda _: None)
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(line["details"]["guesses"] == {"box_columns_guessed": {"made": 1, "right": 1 - (line["case_id"] == wrong.id)}} for line in lines)
    guesses = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]["guesses"]
    assert guesses["box_columns_guessed"] == {"made": 4, "right": 3} and guesses["columns_guessed"] == {"made": 0, "right": 0}
    assert "box_columns_guessed 3 right of 4" in (folder / "report.md").read_text(encoding="utf-8")


def test_pay_stub_comparison_leaves_out_other_documents_counts_a_failing_reader_and_suppresses_few_files(tmp_path, local_model, monkeypatch):
    """A receipt has no pay readers; a reader that raises placed nothing and is counted; fewer than three files are suppressed in the summary."""
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    cases = corpus.cases()
    others = [case.id for case in cases if case.info.document_type == "receipt"][:1] + [case.id for case in cases if case.info.document_type == "paystub"
                                                                                           and case.info.source_kind == "scan"][:1]
    folder = run(corpus, config_for(local_model), case_ids=others, network_guard=False, echo=lambda _: None)
    assert all("pay_readers" not in json.loads(text)["details"] for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines())
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert "pay_readers" not in summary and "read by the pay engine" not in (folder / "report.md").read_text(encoding="utf-8")
    aligned = [case.id for case in cases if "aligned" in case.info.tags and case.info.document_type == "paystub"]
    folder = run(corpus, config_for(local_model), case_ids=aligned[:2], network_guard=False, echo=lambda _: None)
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert summary["pay_readers"] == {"suppressed": True} and summary["guesses"] == {"suppressed": True}

    def broken(*args, **kwargs):
        raise RuntimeError("injected engine fault")

    monkeypatch.setattr("evals.run.paystub_tables.read", broken)
    folder = run(corpus, config_for(local_model), case_ids=aligned[:3], network_guard=False, echo=lambda _: None)
    readers = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]["pay_readers"]
    assert readers["engine"]["failed"] == 3 and readers["engine"]["exact"] == 0 and readers["engine"]["checks_held"] == 0 and "legacy" not in readers
    assert readers["engine"]["values"] > 0


def scripted_bills(corpus, local_model, tmp_path, files=BILL_FILES):
    """The model double for bill files (the five aligned ones unless `files`, a list of (index, choices), says otherwise) in the order a run reads them (case id
    order): what test_bill_engine_generator answers for each file from the generator's inputs, one reply per schema and bill."""
    from evals import bill_layouts
    from test_bill_engine_generator import Generated
    made = {}
    for index, choices in files:
        lines = aligned_bill(index, **choices)["lines"]
        made[hashlib.sha256(("synthetic:pdf:" + "|".join(lines)).encode()).hexdigest()[:16]] = (index, choices)
    replies = {}
    for case_id in sorted(made):
        index, choices = made[case_id]
        reader = object.__new__(Generated)
        reader.evidence = read_original(corpus.case(case_id).original, tmp_path / ("read-" + case_id))
        reader.lines = evidence_lines(reader.evidence)
        reader.local_model = {"requests": []}
        reader.answer(bill_layouts.make(BILL_SEED, index, **choices))
        for schema, found in reader.local_model["by_schema"].items():
            replies.setdefault(schema, []).extend(found)
    local_model["by_schema"] = replies
    return sorted(made)


def test_bill_readers_are_compared_and_the_engine_reads_every_aligned_bill_exactly(tmp_path, local_model):
    """SC-124: `evals.run.run` over the five aligned bill files (the model double answers from the generator's inputs) shows the bill engine alone; it
    records every charge line exactly, splits the three-bill file into three, raises no split reason and guesses nothing wrong; summary.json holds counts only."""
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    chosen = scripted_bills(corpus, local_model, tmp_path)
    folder = run(corpus, config_for(local_model), case_ids=chosen, network_guard=False, echo=lambda _: None)
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sorted(line["case_id"] for line in lines) == chosen
    for line in lines:
        bills = len(corpus.case(line["case_id"]).stubs())
        assert line["status"] == ("split" if bills == 3 else "ok") and line["details"]["split_miss"] is False, line["details"]
        assert line["grades"]["document"]["perfect"] is True and case_pass(line), line["case_id"]
        engine = line["details"]["bill_readers"]["engine"]
        assert (engine["exact"], engine["left_out"], engine["checks_held"], engine["checkable"], engine["split_review"], engine["unplaced"],
                engine["failed"]) == (engine["lines"], 0, bills, bills, 0, 0, False), line["case_id"]
        assert (engine["files_split"], engine["split_right"]) == ((1, 1) if bills == 3 else (0, 0)), line["case_id"]
        assert set(line["details"]["bill_readers"]) == {"engine"} and "pay_readers" not in line["details"]
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert set(summary["bill_readers"]) == {"engine"} and "pay_readers" not in summary
    engine = summary["bill_readers"]["engine"]
    assert engine["documents"] == 5 and engine["lines"] == 39 and engine["exact"] == 39 and engine["left_out"] == 0
    assert engine["checks_held"] == engine["checkable"] == 7 and engine["exact_share"] == engine["checks_share"] == 1.0
    assert (engine["files_split"], engine["split_right"], engine["split_review"], engine["unplaced"], engine["failed"]) == (1, 1, 0, 0, 0)
    assert engine["to_review"] == sum(line["details"]["bill_readers"]["engine"]["to_review"] for line in lines)
    # Every guess is counted by kind and, on this corpus, right; the bill engine's kinds are reported because the run read bills.
    assert set(summary["guesses"]) == set(GUESS_KINDS) | set(BILL_GUESS_KINDS)
    assert all(each["made"] == each["right"] for each in summary["guesses"].values()) and summary["guesses"]["split_changed"] == {"made": 0, "right": 0}
    # summary.json passes the allowlist and holds no provider, description, amount or date of any bill; report.md shows the engine's counts.
    text = (folder / "summary.json").read_text(encoding="utf-8")
    check_summary(json.loads(text))
    for case_id in chosen:
        for bill in corpus.case(case_id).stubs():
            assert bill.fields["provider"].value not in text and bill.fields["due_date"].value not in text and bill.fields["issue_date"].value not in text
            assert all(row["description"] not in text for row in bill.rows)
            assert not [value for value in (bill.fields["amount_due_minor"].value, bill.fields["total_minor"].value) if money(value) in text]
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "read by the bill engine (5 files, 39 charge lines" in report and "pay engine" not in report
    table = [line for line in report.splitlines() if line.startswith(("| Reader | Charge lines", "| Bill engine |"))]
    assert len(table) == 2 and "Files split right" in table[0] and "| Bill engine | 39 of 39 (" in table[1] and "| 7 of 7 |" in table[1] and "| 1 of 1 |" in table[1]
    assert "Guesses the engine made:" in report


def test_bill_readers_count_account_holders_due_now_lines_and_printed_totals_and_only_counts_reach_the_summary(tmp_path, local_model):
    """FR-149 / SC-145: over the five aligned files and the sixth (an account-name line, a due-now line where the amount due would be, a previous balance and
    payments), `account_holder_read`, `due_now` and `amount_due_total` are 0, 0, 0 for each of the five and 1, 1, 1 for the sixth; summary.json passes the
    allowlist and holds no name, label, amount or date."""
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    chosen = scripted_bills(corpus, local_model, tmp_path, files=(*BILL_FILES, *TOTAL_BILL_FILES))
    folder = run(corpus, config_for(local_model), case_ids=chosen, network_guard=False, echo=lambda _: None)
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    counts = sorted([line["details"]["bill_readers"]["engine"][name] for name in ("account_holder_read", "due_now", "amount_due_total")] for line in lines)
    assert counts == [[0, 0, 0]] * 5 + [[1, 1, 1]]
    sixth = next(line for line in lines if line["details"]["bill_readers"]["engine"]["due_now"])
    assert sixth["grades"]["document"]["perfect"] is True and sixth["details"]["bill_readers"]["engine"]["checks_held"] == 1
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    check_summary(summary)
    engine = summary["candidates"]["synthetic"]["bill_readers"]["engine"]
    assert (engine["documents"], engine["account_holder_read"], engine["due_now"], engine["amount_due_total"]) == (6, 1, 1, 1)
    text = (folder / "summary.json").read_text(encoding="utf-8")
    for bill in corpus.case(sixth["case_id"]).stubs():
        assert "Sample" not in text and "Current Charges" not in text and bill.fields["due_date"].value not in text


def test_receipt_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them(tmp_path):
    """FR-175 / SC-167: the existing 59 cases keep their ids and answers; five text-PDF receipt and invoice files in aligned columns follow them, from the
    generator's inputs, and the three-invoice file carries one answer file per invoice."""
    everything = documents()
    keys = ("document_type", "lines", "fields", "rows", "tags", "source", "faded")
    assert hashlib.sha256(json.dumps([{key: document[key] for key in keys} for document in everything[:59]], sort_keys=True).encode()).hexdigest() == BEFORE_RECEIPTS
    added = everything[59:64]
    assert len(everything) == 68 and [document["document_type"] for document in added] == ["receipt"] * 3 + ["bill"] * 2
    assert all(document["tags"] == ["aligned"] and document["source"] == "pdf" and document["layout"] for document in added)
    assert [document["fields"]["receipt_kind"] for document in added[:3]] == ["grocery", "general", "dining"]
    assert [len(document["stubs"] or []) for document in added] == [0, 0, 0, 0, 3] and len({invoice["fields"]["due_date"] for invoice in added[4]["stubs"]}) == 3
    assert added[4]["stubs"][0]["fields"] == added[4]["fields"] and added[4]["stubs"][0]["rows"] == added[4]["rows"]
    assert [document["charges"] for document in added] == [[], [3], [], [], []] and added[1]["rows"][3]["description"] == "Handling"  # CR1-7: RC-ONLINE's summary charge is back.
    assert sum(row["line_total_minor"] for row in added[1]["rows"][:3]) == added[1]["fields"]["subtotal_minor"] and added[1]["rows"][3]["line_total_minor"] == 144
    texts = ["\n".join(document["lines"]) for document in added]
    assert "TOTAL SAVINGS" in texts[0] and "Regular Price" in texts[0] and any(line.endswith(" ea") for line in added[0]["lines"]) and "/lb" in texts[0]
    assert all(word in texts[1] for word in ("Qty", "Price")) and "Tip" in texts[2] and all(text.count("Invoice Number") == len(document["stubs"] or [1]) for text, document in zip(texts[3:], added[3:]))
    assert all(sum(row["line_total_minor"] for row in invoice["rows"]) == invoice["fields"]["total_minor"] for document in added[3:] for invoice in document["stubs"] or [document])
    created = create_synthetic(tmp_path / "synthetic")
    corpus = Corpus(tmp_path / "synthetic")
    files = [corpus.case(case_id) for case_id in created[59:64]]
    assert len(created) == 68 and all(case.info.source_kind == "native_pdf" and case.answers().rows_complete for case in files)
    assert [len(case.stubs()) for case in files] == [1, 1, 1, 1, 3] and [(case.folder / "stubs.json").exists() for case in files] == [False] * 4 + [True]
    assert [aligned_receipt(index, **choices)["lines"] for index, choices in RECEIPT_FILES] == [document["lines"] for document in added]  # The same seed makes the same files.


def scripted_receipts(corpus, local_model, tmp_path, files=RECEIPT_FILES):
    """The model double for receipt and invoice files (the five aligned ones unless `files`, a list of (index, choices), says otherwise) in the order a run reads them
    (case id order): what test_receipt_engine_generator answers for each file from the generator's inputs, one reply per schema and document. A receipt prints no
    date, so the double gives none."""
    from evals import receipt_pdf_layouts
    from test_receipt_engine_generator import Generated, GeneratedInvoice

    class Receipt(Generated):
        def header(self, merchant, summary=None, **fields):
            return super().header(merchant, summary, **{"purchase_date": MISSING, **fields})

    made = {}
    for index, choices in files:
        made[hashlib.sha256(("synthetic:pdf:" + "|".join(aligned_receipt(index, **choices)["lines"])).encode()).hexdigest()[:16]] = (index, choices)
    replies = {}
    for case_id in sorted(made):
        index, choices = made[case_id]
        layout = receipt_pdf_layouts.make(RECEIPT_SEED, index, **choices)
        reader = object.__new__(GeneratedInvoice if layout.choices["kind"] == "invoice" else Receipt)
        reader.evidence = read_original(corpus.case(case_id).original, tmp_path / ("read-" + case_id))
        reader.lines = evidence_lines(reader.evidence)
        reader.local_model = {"requests": []}
        reader.answer(layout)
        for schema, found in reader.local_model["by_schema"].items():
            replies.setdefault(schema, []).extend(found)
    local_model["by_schema"] = replies
    return sorted(made)


def test_receipt_tables_are_compared_and_the_item_engine_reads_every_aligned_file_exactly(tmp_path, local_model):
    """FR-175 / SC-167: `evals.run.run` over the five aligned receipt and invoice files (the model double answers from the generator's inputs) shows the item engine
    alone; every line is exact, the three-invoice file is split right, every guess is right and summary.json holds counts only."""
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    chosen = scripted_receipts(corpus, local_model, tmp_path)
    folder = run(corpus, config_for(local_model), case_ids=chosen, network_guard=False, echo=lambda _: None)
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sorted(line["case_id"] for line in lines) == chosen
    for line in lines:
        documents_of = len(corpus.case(line["case_id"]).stubs())
        assert line["status"] == ("split" if documents_of == 3 else "ok") and line["details"].get("split_miss", False) is False, line["details"]
        assert line["grades"]["document"]["perfect"] is True and case_pass(line), line["case_id"]
        engine = line["details"]["receipt_tables"]["engine"]
        assert (engine["exact"], engine["left_out"], engine["checks_held"], engine["checkable"], engine["unplaced"], engine["failed"]) == (
            engine["lines"], 0, documents_of, documents_of, 0, False), line["case_id"]
        assert (engine["files_split"], engine["split_right"]) == ((1, 1) if documents_of == 3 else (0, 0)), line["case_id"]
        assert set(line["details"]["receipt_tables"]) == {"engine"} and "bill_readers" not in line["details"] and "pay_readers" not in line["details"]
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert set(summary["receipt_tables"]) == {"engine"} and "bill_readers" not in summary
    engine = summary["receipt_tables"]["engine"]
    assert set(engine) == {"documents", "lines", "exact", "left_out", "checkable", "checks_held", "to_review", "unplaced", "failed", "files_split", "split_right",
                           "exact_share", "checks_share"}
    assert engine["documents"] == 5 and engine["lines"] == engine["exact"] > 0 and engine["left_out"] == 0
    assert engine["checks_held"] == engine["checkable"] == 7 and engine["exact_share"] == engine["checks_share"] == 1.0
    assert (engine["files_split"], engine["split_right"], engine["unplaced"], engine["failed"]) == (1, 1, 0, 0)
    assert engine["to_review"] == sum(line["details"]["receipt_tables"]["engine"]["to_review"] for line in lines)
    # Every guess is counted by kind (the item engine's kinds are reported because the run read receipts) and, on this corpus, right.
    assert set(summary["guesses"]) == set(GUESS_KINDS) | set(RECEIPT_GUESS_KINDS)
    assert all(each["made"] == each["right"] for each in summary["guesses"].values())
    # summary.json passes the allowlist and holds no merchant, description, amount or date of any file; report.md shows the engine's counts.
    text = (folder / "summary.json").read_text(encoding="utf-8")
    check_summary(json.loads(text))
    for case_id in chosen:
        for answers in corpus.case(case_id).stubs():
            assert all(isinstance(value, str) is False or value not in text for name, value in ((name, field.value) for name, field in answers.fields.items())
                       if name in ("merchant", "provider", "issue_date", "due_date"))
            assert all(row["description"] not in text for row in answers.rows)
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "read by the item engine (5 files" in report and "| Item engine |" in report and "Guesses the engine made:" in report


def test_receipt_guesses_are_counted_by_kind_and_right_when_the_values_chosen_equal_the_answers(tmp_path):
    """FR-175: the item engine's guess kinds are counted for a receipt's record, and judged against the answers like the others (an invoice file's records are counted
    with the bills'); a kind the engine does not have is not counted."""
    answers = receipt_answers(**{name: "correct" for name in CRITICAL_FIELDS["receipt"]})
    answers.rows_complete = True
    record = {"merchant": "Local Test Cafe", "purchase_date": "2026-09-22", "currency": "USD", "subtotal_minor": 2000, "tax_minor": 200, "tip_minor": 300, "total_minor": 2500,
              "items": [{"description": "LATTE", "line_total_minor": 500}, {"description": "LATTE", "line_total_minor": 500}, {"description": "SANDWICH", "line_total_minor": 1000}],
              "details": {"guesses": [{"kind": "line_total_worked_out"}, {"kind": "item_column"}, {"kind": "nothing_known"}]}}
    from evals.run import grade_case

    class Case:
        def stubs(self):
            return [answers]

    details = {}
    assert grade_case(Case(), answers, record, details)["document"]["perfect"] in (True, None)
    assert details["guesses"] == {"line_total_worked_out": {"made": 1, "right": 1}, "item_column": {"made": 1, "right": 1}}
    assert set(RECEIPT_GUESS_KINDS) == {"item_column", "unclassified_row", "line_total_worked_out"}
    wrong = {**record, "total_minor": 2600}
    details = {}
    grade_case(Case(), answers, wrong, details)
    assert details["guesses"]["item_column"] == {"made": 1, "right": 0}


def test_receipt_table_comparison_leaves_out_image_receipts_counts_a_failing_engine_and_suppresses_few_files(tmp_path, local_model, monkeypatch):
    """A photographed receipt has no receipt tables; an engine that raises placed nothing and is counted; fewer than three files are suppressed in the summary."""
    corpus = Corpus(tmp_path / "synthetic")
    created = create_synthetic(corpus.root)
    scans = [case.id for case in corpus.cases() if case.info.document_type in ("receipt", "bill") and case.info.source_kind == "scan"][:2]
    folder = run(corpus, config_for(local_model), case_ids=scans, network_guard=False, echo=lambda _: None)
    assert all("receipt_tables" not in json.loads(text)["details"] for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines())
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert "receipt_tables" not in summary and "read by the item engine" not in (folder / "report.md").read_text(encoding="utf-8")
    chosen = scripted_receipts(corpus, local_model, tmp_path)
    folder = run(corpus, config_for(local_model), case_ids=chosen[:2], network_guard=False, echo=lambda _: None)
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert summary["receipt_tables"] == {"suppressed": True} and summary["guesses"] == {"suppressed": True}
    # The bill engine does not count an invoice file, and the item engine does not count a bill.
    assert "bill_readers" not in summary
    assert len(created) == 68

    def broken(*args, **kwargs):
        raise RuntimeError("injected engine fault")

    monkeypatch.setattr("evals.run.receipt_tables.read", broken)
    folder = run(corpus, config_for(local_model), case_ids=chosen[:3], network_guard=False, echo=lambda _: None)
    readers = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]["receipt_tables"]
    assert readers["engine"]["failed"] == 3 and readers["engine"]["exact"] == 0 and readers["engine"]["checks_held"] == 0
    assert readers["engine"]["lines"] > 0 and readers["engine"]["left_out"] == readers["engine"]["lines"]


def test_bill_comparison_leaves_out_image_bills_counts_a_failing_engine_and_suppresses_few_files(tmp_path, local_model, monkeypatch):
    """A photographed bill has no bill readers; an engine that raises placed nothing and is counted; fewer than three files are suppressed in the summary."""
    corpus = Corpus(tmp_path / "synthetic")
    created = create_synthetic(corpus.root)
    cases = corpus.cases()
    others = [case.id for case in cases if case.info.document_type == "receipt"][:1] + [case.id for case in cases if case.info.document_type == "bill"
                                                                                           and case.info.source_kind == "scan"][:1]
    folder = run(corpus, config_for(local_model), case_ids=others, network_guard=False, echo=lambda _: None)
    assert all("bill_readers" not in json.loads(text)["details"] for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines())
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert "bill_readers" not in summary and "read by the bill engine" not in (folder / "report.md").read_text(encoding="utf-8")
    aligned = sorted(created[53:59])  # The bill generator's six (the invoice files after them are read by the item engine).
    folder = run(corpus, config_for(local_model), case_ids=aligned[:2], network_guard=False, echo=lambda _: None)
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert summary["bill_readers"] == {"suppressed": True} and summary["guesses"] == {"suppressed": True}

    def broken(*args, **kwargs):
        raise RuntimeError("injected engine fault")

    monkeypatch.setattr("evals.run.bill_tables.read", broken)
    folder = run(corpus, config_for(local_model), case_ids=aligned[:3], network_guard=False, echo=lambda _: None)
    readers = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]["bill_readers"]
    assert readers["engine"]["failed"] == 3 and readers["engine"]["exact"] == 0 and readers["engine"]["checks_held"] == 0
    assert readers["engine"]["lines"] > 0 and readers["engine"]["left_out"] == readers["engine"]["lines"]


def test_bill_reader_counts_lines_checks_and_the_split_and_never_text():
    """graders.bill_reader: lines are matched by amount (a credit by magnitude), the lines check needs every line placed, and the split is right only when the
    parts are the file's bills."""
    def bill(due, new, lines):
        fields = {name: FieldAnswer(value=None, state="unchecked") for name in CRITICAL_FIELDS["bill"]}
        fields.update(amount_due_minor=FieldAnswer(value=due, state="correct"), total_minor=FieldAnswer(value=new, state="correct"))
        return Answers(document_type="bill", fields=fields, rows=[{"description": f"line {n}", "line_total_minor": amount, "line_holder": None}
                                                                  for n, amount in enumerate(lines)], rows_state="correct", rows_complete=True)
    one, two = bill(1500, 1500, [2000, -500]), bill(900, 900, [900])
    right = bill_reader([one], [2000, 500], [{1500}])
    assert right == {"lines": 2, "exact": 2, "left_out": 0, "checkable": 1, "checks_held": 1, "unplaced": None, "files_split": 0, "split_right": 0,
                     "split_review": 0, "failed": False, "account_holder_read": 0, "due_now": 0, "amount_due_total": 0}
    missed = bill_reader([one], [2000], [{1500}], reasons=2, unplaced=1)
    assert (missed["exact"], missed["left_out"], missed["checks_held"], missed["unplaced"], missed["split_review"]) == (1, 1, 0, 1, 1)
    both = bill_reader([one, two], [900, 500, 2000], [{1500, 2000}, {900}])
    assert (both["lines"], both["exact"], both["checks_held"], both["files_split"], both["split_right"]) == (3, 3, 2, 1, 1)
    assert bill_reader([one, two], [900, 500, 2000], [{1500, 2000, 900}])["split_right"] == 0  # Left as one bill: the file split is missed.
    assert bill_reader([one], [2000, 500], [{1500}, {7}])["files_split"] == 1 and bill_reader([one], [2000, 500], [{1500}, {7}])["split_right"] == 0
    failed = bill_reader([one, two], [900], [], failed=True)
    assert (failed["exact"], failed["left_out"], failed["checks_held"], failed["split_right"], failed["failed"]) == (0, 3, 0, 0, True)


def test_receipt_reader_counts_items_on_their_row_split_from_it_or_unread_and_never_text():
    """graders.receipt_reader: an item's price on its name's line is on its row; a price on a line of its own within two lines of the name is split; a
    reworded name can't be placed; each line holds one item's amount, so identical items need two lines."""
    rows = [{"description": "LATTE", "line_total_minor": 500}, {"description": "LATTE", "line_total_minor": 500},
            {"description": "Bottled Water", "line_total_minor": 395}, {"description": "Side salad", "line_total_minor": 0}]
    whole = [("LATTE 5.00", {500}), ("LATTE 5.00", {500}), ("BOTTLED WATER 3.95", {395}), ("Side salad", set())]
    assert receipt_reader(rows, whole) == {"items": 3, "on_row": 3, "split_rows": 0, "amount_only": 0, "amount_missing": 0, "whole": 1, "failed": False}
    # v7's split: the price on the next line, or after a side line below the item.
    split = [("LATTE", set()), ("5.00", {500}), ("LATTE 5.00", {500}), ("Bottled Water", set()), ("no ice", set()), ("3.95", {395})]
    assert receipt_reader(rows, split) == {"items": 3, "on_row": 1, "split_rows": 2, "amount_only": 0, "amount_missing": 0, "whole": 0, "failed": False}
    # One LATTE line for two lattes: the second price is read nowhere else. A name not on the receipt can't be placed.
    reworded = [{"description": "Mineral drink", "line_total_minor": 395}]
    assert receipt_reader(rows[:2], whole[:1])["amount_missing"] == 1 and receipt_reader(reworded, whole)["amount_only"] == 1
    # A price far from its name is not a split.
    far = [("Bottled Water", set()), ("a", set()), ("b", set()), ("c", set()), ("3.95", {395})]
    assert receipt_reader(rows[2:3], far)["amount_only"] == 1
    # A refund's amount is compared by magnitude; a receipt with only $0.00 lines has no items and is never whole.
    assert receipt_reader([{"description": "LATTE", "line_total_minor": -500}], whole)["on_row"] == 1
    assert receipt_reader(rows[3:], whole) == {"items": 0, "on_row": 0, "split_rows": 0, "amount_only": 0, "amount_missing": 0, "whole": 0, "failed": False}
    assert receipt_reader(rows, [], failed=True) == {"items": 3, "on_row": 0, "split_rows": 0, "amount_only": 0, "amount_missing": 0, "whole": 0,
                                                     "failed": True}


def test_receipt_readers_read_prices_with_a_tax_code_or_thousands_and_only_for_checked_receipt_items(tmp_path):
    from types import SimpleNamespace
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    case = next(case for case in corpus.cases() if case.info.document_type == "receipt" and case.answers().rows)
    answers = case.answers()
    answers.rows = [{"description": "Espresso machine", "line_total_minor": 123456}, {"description": "Bread", "line_total_minor": 395}]
    answers.rows_state = "correct"
    reading = SimpleNamespace(lines=[SimpleNamespace(text="ESPRESSO MACHINE 1,234.56"), SimpleNamespace(text="BREAD 3.95A")])
    assert receipt_readers(case, answers, reading)["on_row"] == 2
    assert receipt_readers(case, answers, None) is None
    answers.rows_state = "unchecked"
    assert receipt_readers(case, answers, reading) is None
    statement = next(case for case in corpus.cases() if case.info.document_type == "bank_statement")
    assert receipt_readers(statement, statement.answers(), reading) is None
    answers.rows_state = "correct"
    assert receipt_readers(case, answers, SimpleNamespace(lines=[SimpleNamespace(text=7)]))["failed"] is True  # Lines that can't be read are counted as failed.


def test_receipt_rows_reach_the_summary_as_counts_only_and_few_receipts_are_suppressed(tmp_path):
    corpus = Corpus(tmp_path / "corpus")
    create_synthetic(corpus.root)
    folder = corpus.root / "results" / "20261003T000000Z-abcdef"
    folder.mkdir(parents=True)
    manifest = {"format": "home-manager-eval-run/1", "run_id": folder.name, "started_at": "2026-10-03T00:00:00Z", "finished_at": "2026-10-03T00:01:00Z",
                "split": "test", "repeat": 1, "cases": 4, "git": "abc1234", "extraction_version": "typed-extraction-v16",
                "vision_version": "receipt-vision-v7-indent", "base_url": "http://127.0.0.1:1234/v1", "formats": ["v7-lines"],
                "candidates": [{"name": "m@v7-lines", "vision": "v", "reasoning": "r", "reading_format": "v7-lines", "identity": {}}]}
    (folder / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    receipts = [case for case in corpus.cases() if case.info.document_type == "receipt"][:3]
    counted = [{"items": 4, "on_row": 4, "split_rows": 0, "amount_only": 0, "amount_missing": 0, "whole": 1, "failed": False},
               {"items": 3, "on_row": 1, "split_rows": 1, "amount_only": 1, "amount_missing": 0, "whole": 0, "failed": False},
               {"items": 2, "on_row": 0, "split_rows": 0, "amount_only": 0, "amount_missing": 2, "whole": 0, "failed": False}]

    def write(chosen):
        lines = [{"run_id": folder.name, "candidate": "m@v7-lines", "run_index": 0, "case_id": case.id, "donor": case.info.donor, "split": "test",
                  "document_type": "receipt", "source_kind": "phone_photo", "pages": 1, "tags": case.info.tags, "status": "ok", "type_correct": True,
                  "grades": grade(case.answers(), {"merchant": "SECRETMERCHANT"}), "details": {"wall_seconds": 3.0, "receipt_rows": rows}}
                 for case, rows in chosen]
        (folder / "results.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        rebuild(corpus, folder)
        return json.loads((folder / "summary.json").read_text(encoding="utf-8"))

    summary = write(list(zip(receipts, counted)))
    assert check_summary(summary) is summary and "SECRETMERCHANT" not in json.dumps(summary)
    assert summary["candidates"]["m@v7-lines"]["receipt_rows"] == {"documents": 3, "items": 9, "on_row": 5, "split_rows": 1, "amount_only": 1,
                                                                   "amount_missing": 2, "receipts_whole": 1, "failed": 0, "on_row_share": 0.5556}
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "5 of 9 items (55.6%) read with their price on the same line; 1 split from their price" in report and "1 of 3 receipts kept every item whole." in report
    assert write(list(zip(receipts, counted))[:2])["candidates"]["m@v7-lines"]["receipt_rows"] == {"suppressed": True}
    with pytest.raises(ValueError):
        check_summary({**summary, "candidates": {"m@v7-lines": {**summary["candidates"]["m@v7-lines"], "receipt_rows": {"items": "LATTE"}}}})


# The shareable summary -----------------------------------------------------------------------------------------------

def test_the_summary_never_holds_private_values(tmp_path):
    corpus = Corpus(tmp_path / "corpus")
    create_synthetic(corpus.root)
    secrets = ["SECRETMERCHANT", "OTHERSECRET", "P:/Finances/secret.pdf", "123-45-6789", "4111111111111111", "987654321"]
    folder = corpus.root / "results" / "20261003T000000Z-abcdef"
    folder.mkdir(parents=True)
    run_manifest = {"format": "home-manager-eval-run/1", "run_id": folder.name, "started_at": "2026-10-03T00:00:00Z", "finished_at": "2026-10-03T00:01:00Z",
                    "split": "test", "repeat": 1, "cases": 4, "git": "abc1234", "extraction_version": "typed-extraction-v16",
                    "vision_version": "receipt-vision-v5-text", "base_url": "http://127.0.0.1:1234/v1",
                    "candidates": [{"name": "m", "vision": "v", "reasoning": "r", "identity": {"vision": {"quantization": "Q4_K_M"}, "reasoning": {}}}]}
    (folder / "run.json").write_text(json.dumps(run_manifest), encoding="utf-8")
    lines = []
    for case in corpus.cases():
        answers = case.answers()
        if answers.document_type == "receipt":
            answers.fields["merchant"].value = "SECRETMERCHANT"
        record = {name: answer.value for name, answer in answers.fields.items()}
        record.update(merchant="OTHERSECRET", total_minor=987654321)
        lines.append({"run_id": folder.name, "candidate": "m", "run_index": 0, "case_id": case.id, "donor": case.info.donor, "split": "test",
                      "document_type": case.info.document_type, "source_kind": "scan", "pages": 1, "tags": case.info.tags, "status": "ok",
                      "type_correct": True, "grades": grade(answers, record),
                      "details": {"wall_seconds": 3.0, "error": "P:/Finances/secret.pdf 123-45-6789 4111111111111111", "first_try_valid": True}})
    # A document that could not be read counts as a processing failure, not as wrong fields.
    lines.append({**lines[0], "status": "read_failed", "type_correct": None, "grades": None, "run_index": 1,
                  "details": {"failure": "schema_fail", "error": "SECRETMERCHANT 4111111111111111", "first_try_valid": False}})
    (folder / "results.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    rebuild(corpus, folder)
    text = (folder / "summary.json").read_text(encoding="utf-8")
    assert not [secret for secret in secrets if secret in text]
    count = len(corpus.cases())
    stats = json.loads(text)["candidates"]["m"]
    assert stats["status"] == {"ok": count, "read_failed": 1} and stats["documents"]["fully_checked"] == count
    assert stats["failures"] == {"schema_fail": 1} and stats["first_try"] == {"valid": count, "of": count + 1}
    assert stats["strata"]["tag"]["non_usd"]["cases"] == 5 and stats["strata"]["tag"]["injection"] == {"suppressed": True}
    # No row lists were extracted, so no case passes; one case was run twice and scored 0 the second time.
    consistency = stats["consistency"]
    assert {key: consistency[key] for key in ("cases", "pass_all", "pass_any", "repeats")} == {"cases": count, "pass_all": 0, "pass_any": 0, "repeats": 2}
    assert consistency["score_spread"] > 0
    good = json.loads(text)
    for bad in ({**good, "note": "x"}, {**good, "git": "C:/Users/someone"}, {**good, "candidates": {"P:/Finances": {}}},
                {**good, "candidates": {"m": {**good["candidates"]["m"], "runs": "SECRETMERCHANT"}}}):
        with pytest.raises(ValueError):
            check_summary(bad)


# Reading formats (specs/receipt-layout-eval FR-21, FR-22; SC-12, SC-15) ---------------------------------------------------------

def spans_of(lines):
    """A spans reading of printed lines: one piece per line, stacked down the page with a common left edge."""
    return spans_answer([(text, [10, 20 + 40 * number, 10 + 10 * len(text), 50 + 40 * number]) for number, text in enumerate(lines)])


def test_a_documents_run_with_formats_runs_each_variant_end_to_end_and_the_summary_carries_the_label(extracted, local_model, tmp_path):  # noqa: F811
    from evals.report import ENUM_VALUES
    from home_manager.models.vision import READING_FORMATS
    manager, receipt_id = extracted
    corpus = Corpus.create(tmp_path / "corpus")
    [case_id] = intake.add(corpus, donation_bundle(manager, receipt_id, tmp_path), rng=AlwaysTest())
    intake.admit(corpus, case_id)
    spans_run = scripted(receipt_summary())
    spans_run[0] = spans_of(RECEIPT)
    local_model["outputs"] = scripted(receipt_summary()) + spans_run
    folder = run(corpus, config_for(local_model), network_guard=False, echo=lambda _: None, formats=["v7-lines", "spans"])
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(line["candidate"], line["reading_format"], line["prompt_version"], line["status"]) for line in lines] == [
        ("synthetic@v7-lines", "v7-lines", READING_FORMATS["v7-lines"], "ok"), ("synthetic@spans", "spans", READING_FORMATS["spans"], "ok")]
    assert all(line["grades"]["document"]["perfect"] and line["details"]["budget_retry"] is False for line in lines), lines
    reads = [request["response_format"]["json_schema"]["name"] for request in local_model["requests"]
             if "response_format" in request and request["response_format"]["json_schema"]["name"].startswith("document_")]
    assert reads[-2:] == ["document_transcription", "document_text_spans"]  # The fixture's own reading came first.
    manifest = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert manifest["formats"] == ["v7-lines", "spans"]
    assert [(candidate["name"], candidate["reading_format"], candidate["prompt_version"]) for candidate in manifest["candidates"]] == [
        ("synthetic@v7-lines", "v7-lines", READING_FORMATS["v7-lines"]), ("synthetic@spans", "spans", READING_FORMATS["spans"])]
    text = (folder / "summary.json").read_text(encoding="utf-8")
    summary = json.loads(text)
    assert {name: value["reading_format"] for name, value in summary["candidates"].items()} == {"synthetic@v7-lines": "v7-lines", "synthetic@spans": "spans"}
    assert check_summary(summary) is summary and "prompt_version" not in text and ENUM_VALUES["reading_format"] == set(READING_FORMATS)
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "**Format comparison: no model is ranked.**" in report and "passes the gate" not in report and "| Rank |" not in report
    assert "Reading format: spans (receipt-vision-spans-1)." in report
    # The default run still names no format in its summary.
    local_model["outputs"] = scripted(receipt_summary())
    plain = run(corpus, config_for(local_model), network_guard=False, echo=lambda _: None)
    assert "reading_format" not in (plain / "summary.json").read_text(encoding="utf-8")
    assert json.loads((plain / "run.json").read_text(encoding="utf-8"))["formats"] == []
    assert "**synthetic is the only candidate that passes the gate.**" in (plain / "report.md").read_text(encoding="utf-8")


def test_a_documents_dry_run_with_formats_counts_vision_calls_without_native_pdf_pages(tmp_path, local_model):
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    said = []
    assert run(corpus, config_for(local_model), repeat=2, network_guard=False, echo=said.append, dry_run=True, formats=["v7-lines", "spans"]) is None
    cases = corpus.cases(("admitted",), "test")
    pages = sum(case.info.pages for case in cases if case.info.source_kind != "native_pdf")
    assert pages == 38 and sum(case.info.pages for case in cases) == 86  # A text page is never sent to the vision model.
    assert said[0].startswith("Dry run: 68 test cases x 2 candidates x 2 repeats = 272 documents.")
    assert said[1:] == ["  synthetic@v7-lines: vision synthetic-vision, reasoning synthetic-reasoning",
                        "  synthetic@spans: vision synthetic-vision, reasoning synthetic-reasoning",
                        "  v7-lines: 68 documents x 1 candidate x 2 repeats, about 76 vision calls",
                        "  spans: 68 documents x 1 candidate x 2 repeats, about 76 vision calls"]
    said.clear()
    run(corpus, config_for(local_model), network_guard=False, echo=said.append, dry_run=True, formats=["spans"], compare_schema=True)
    assert said[-1] == "  spans: 68 documents x 2 candidates x 1 repeat, about 76 vision calls" and "  synthetic@spans@no-schema: vision" in said[2]
    assert local_model["requests"] == [] and not (corpus.root / "results").exists()


def test_formats_are_checked_before_any_server_contact_and_a_remote_server_is_refused_as_without_them(tmp_path, local_model, monkeypatch):
    from evals.tasks.runner import run_tasks
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    contacted = []
    monkeypatch.setattr("evals.run.check_server", lambda *args, **kwargs: contacted.append(args))
    for formats, message in ((["nope"], "Unknown reading formats: 'nope'. Choose from: v7-lines, v6-text, layout-text, spans"), (["spans", "spans"], "once")):
        with pytest.raises(ValueError, match=message):
            run(corpus, config_for(local_model), network_guard=False, echo=lambda _: None, formats=formats)
        with pytest.raises(ValueError, match=message):
            run_tasks(config_for(local_model), network_guard=False, echo=lambda _: None, formats=formats)
    assert contacted == [] and local_model["requests"] == [] and not (corpus.root / "results").exists()
    monkeypatch.undo()
    # SC-15: the guard's rules are the same with and without formats.
    remote = {**config_for(local_model), "base_url": "http://192.168.1.5:1234/v1"}
    for formats in (None, ["spans"], ["v7-lines", "spans"]):
        with pytest.raises(GuardError, match="this computer only"):
            run(corpus, remote, network_guard=False, echo=lambda _: None, dry_run=True, formats=formats)
        with pytest.raises(GuardError, match="this computer only"):
            run_tasks(remote, network_guard=False, echo=lambda _: None, dry_run=True, formats=formats)
    relay = {**config_for(local_model), "base_url": "http://127.0.0.1:8766/v1"}
    with pytest.raises(GuardError, match="relay"):
        run(corpus, relay, network_guard=False, echo=lambda _: None, dry_run=True, formats=["spans"])
    assert local_model["requests"] == []


def test_a_format_run_summary_holds_only_the_format_label_and_never_a_seeded_private_value(tmp_path):
    corpus = Corpus(tmp_path / "corpus")
    create_synthetic(corpus.root)
    secrets = ["SECRETMERCHANT", "OTHERSECRET", "P:/Finances/secret.pdf", "123-45-6789", "4111111111111111", "987654321"]
    folder = corpus.root / "results" / "20261003T000000Z-abcdef"
    folder.mkdir(parents=True)
    candidate = {"name": "m@spans", "vision": "v", "reasoning": "r", "reading_format": "spans", "prompt_version": "receipt-vision-spans-1",
                 "identity": {"vision": {"quantization": "Q4_K_M"}, "reasoning": {}}}
    manifest = {"format": "home-manager-eval-run/1", "run_id": folder.name, "started_at": "2026-10-03T00:00:00Z", "finished_at": "2026-10-03T00:01:00Z",
                "split": "test", "repeat": 1, "cases": 4, "git": "abc1234", "extraction_version": "typed-extraction-v16",
                "vision_version": "receipt-vision-v7-indent", "base_url": "http://127.0.0.1:1234/v1", "formats": ["spans"], "candidates": [candidate]}
    (folder / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    lines = []
    for case in corpus.cases():
        answers = case.answers()
        record = {name: answer.value for name, answer in answers.fields.items()}
        lines.append({"run_id": folder.name, "candidate": "m@spans", "reading_format": "SECRETMERCHANT", "prompt_version": "P:/Finances/secret.pdf",
                      "run_index": 0, "case_id": case.id, "donor": case.info.donor, "split": "test", "document_type": case.info.document_type,
                      "source_kind": "scan", "pages": 1, "tags": case.info.tags, "status": "ok", "type_correct": True, "grades": grade(answers, record),
                      "details": {"wall_seconds": 3.0, "error": "123-45-6789 4111111111111111 987654321", "first_try_valid": True, "budget_retry": False}})
    (folder / "results.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    rebuild(corpus, folder)
    text = (folder / "summary.json").read_text(encoding="utf-8")
    assert not [secret for secret in secrets if secret in text]
    summary = json.loads(text)
    assert summary["candidates"]["m@spans"]["reading_format"] == "spans" and "prompt_version" not in text
    # A private string in the format's place is refused, wherever it comes from.
    nested = {"vision": "SECRETMERCHANT", "amount_due_total": 987654321}
    for bad in ("SECRETMERCHANT", "P:/Finances/secret.pdf", "spans, v7-lines", "", nested, ["spans"], 7, True, None):
        with pytest.raises(ValueError):
            check_summary({**summary, "candidates": {"m@spans": {**summary["candidates"]["m@spans"], "reading_format": bad}}})
        if bad:  # An empty label is no label.
            with pytest.raises(ValueError):
                rebuild_with_format(corpus, folder, manifest, bad)
    with pytest.raises(ValueError):
        check_summary({**summary, "candidates": {"m@spans": {**summary["candidates"]["m@spans"], "prompt_version": "receipt-vision-spans-1"}}})
    assert "SECRETMERCHANT" not in (folder / "summary.json").read_text(encoding="utf-8")  # The refused rebuilds left the file as it was.


@pytest.mark.parametrize("bad", [{"vision": "SECRETMERCHANT", "amount_due_total": 987654321}, ["spans"], 7, True, None, "SECRETMERCHANT"])
def test_an_enum_key_holds_only_one_allowed_string_never_a_nested_value(bad):
    candidate = {"vision": "v", "reasoning": "r", "reading_format": "spans"}
    data = {"format": SUMMARY_FORMAT, "candidates": {"m@spans": candidate}}
    assert check_summary(data) is data
    for value in ({**candidate, "reading_format": bad}, {**candidate, "reading_format": bad, "vision": "v"}):
        with pytest.raises(ValueError):
            check_summary({**data, "candidates": {"m@spans": value}})
    with pytest.raises(ValueError):
        check_summary({**data, "split": bad})


def rebuild_with_format(corpus, folder, manifest, value):
    changed = {**manifest, "candidates": [{**manifest["candidates"][0], "reading_format": value}]}
    (folder / "run.json").write_text(json.dumps(changed), encoding="utf-8")
    try:
        rebuild(corpus, folder)
    finally:
        (folder / "run.json").write_text(json.dumps(manifest), encoding="utf-8")


# Investment statements (specs/pdf-table-engine-investments FR-199, SC-188) ---------------------------------------------------

def test_investment_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them(tmp_path):
    """FR-199 / SC-188: the existing 64 cases keep their ids and answers; four text-PDF investment statement files follow them, from the generator's inputs, and the
    household file carries one answer file per account."""
    from evals import investment_pdf_layouts

    everything = documents()
    keys = ("document_type", "lines", "fields", "rows", "tags", "source", "faded")
    assert hashlib.sha256(json.dumps([{key: document[key] for key in keys} for document in everything[:64]], sort_keys=True).encode()).hexdigest() == BEFORE_INVESTMENTS
    added = everything[64:]
    assert len(everything) == 68 and [document["document_type"] for document in added] == ["investment_statement"] * 4
    assert all(document["tags"] == ["aligned"] and document["source"] == "pdf" and document["layout"] for document in added)
    assert [len(document["stubs"] or []) for document in added] == [0, 0, 0, 2]
    assert added[3]["stubs"][0]["fields"] == added[3]["fields"] and added[3]["stubs"][0]["rows"] == added[3]["rows"]
    assert len({stub["fields"]["ending_value_minor"] for stub in added[3]["stubs"]}) == 2
    texts = ["\n".join(document["lines"]) for document in added]
    assert "Account Summary" in texts[0] and "Balance by Source" in texts[1] and "Accrued Interest" in texts[2] and "Household Summary" in texts[3]
    assert "XXXX-" in texts[3] and all(document["fields"]["currency"] in text for document, text in zip(added, texts))
    for (index, choices), document in zip(INVESTMENT_FILES, added):
        layout = investment_pdf_layouts.make(INVESTMENT_SEED, index, **choices)
        for account, answers in zip(layout.accounts, document["stubs"] or [document]):  # The holdings and cash printed apart, with accrued interest, make the ending value.
            assert sum(row["value_minor"] for row in answers["rows"]) + (account["accrued"] or 0) == answers["fields"]["ending_value_minor"]
            assert [row["quantity"] is None for row in answers["rows"]].count(True) == (1 if account["cash_apart"] is not None or any(r["cash"] for r in account["holdings"]) else 0)
    created = create_synthetic(tmp_path / "synthetic")
    corpus = Corpus(tmp_path / "synthetic")
    files = [corpus.case(case_id) for case_id in created[64:]]
    assert len(created) == 68 and all(case.info.source_kind == "native_pdf" and case.answers().rows_complete for case in files)
    assert all(case.info.document_type == "investment_statement" and case.answers().document_type == "investment_statement" for case in files)
    assert [len(case.stubs()) for case in files] == [1, 1, 1, 2] and [(case.folder / "stubs.json").exists() for case in files] == [False] * 3 + [True]
    assert [aligned_investment(index, **choices)["lines"] for index, choices in INVESTMENT_FILES] == [document["lines"] for document in added]  # The same seed makes the same files.


def test_the_answers_format_accepts_investment_statements_and_a_donation_still_offers_none():
    """FR-199: critical fields institution, period end, currency and ending value; holdings rows with description, quantity and value; the format stays /2 and an answers file
    of another type reads as before; a donation offers no investment statement."""
    from home_manager.core.answers import ANSWERS_FORMAT, DOCUMENT_TYPES, FORMATS, LABELS
    from home_manager.documents.donations import RECORD_DOCUMENT_TYPES

    assert CRITICAL_FIELDS["investment_statement"] == ("institution", "period_end", "currency", "ending_value_minor")
    assert ROWS["investment_statement"] == ("holdings", ("description", "quantity", "value_minor")) and "investment_statement" in DOCUMENT_TYPES
    assert ANSWERS_FORMAT == "home-manager-answers/2" and FORMATS == ("home-manager-answers/1", ANSWERS_FORMAT, "home-manager-answers/3")
    assert {LABELS[name] for name in ("ending_value_minor", "quantity", "value_minor")} == {"Ending value", "Quantity", "Value"}
    fields = {"institution": "Synth Brokerage", "period_end": "2026-10-31", "currency": "USD", "ending_value_minor": 1000000}
    rows = [{"description": "SYNTH MARKET ETF", "quantity": "10.5", "value_minor": 700000}, {"description": "Cash Sweep", "quantity": None, "value_minor": 300000}]
    answers = Answers(document_type="investment_statement", fields={name: {"value": value, "state": "correct"} for name, value in fields.items()},
                      rows=rows, rows_state="correct", rows_complete=True)
    assert answers.checked_fields() == fields and Answers.model_validate_json(answers.model_dump_json()) == answers
    with pytest.raises(ValueError):
        Answers(document_type="investment_statement", fields={name: {"value": value, "state": "correct"} for name, value in fields.items()},
                rows=[{"description": "X", "value_minor": 1}], rows_state="correct", rows_complete=True)
    with pytest.raises(ValueError):
        Answers(document_type="investment_statement", fields={name: {"value": value, "state": "correct"} for name, value in {**fields, "ending_value_minor": "10"}.items()})
    old = Answers.model_validate({"format": "home-manager-answers/1", "document_type": "bill", "fields": {name: {"value": None, "state": "unchecked"} for name in CRITICAL_FIELDS["bill"]}})
    assert old.format == ANSWERS_FORMAT and old.document_type == "bill"
    assert "investment_statement" not in {kind for kinds in RECORD_DOCUMENT_TYPES.values() for kind in kinds}


def test_an_investment_statement_is_graded_by_its_holdings_with_the_description_read_from_the_name():
    """FR-199: the normalized holding keeps its `name`; a row's description is graded through it, its quantity and value exactly."""
    fields = {"institution": "Synth Brokerage", "period_end": "2026-10-31", "currency": "USD", "ending_value_minor": 1000000}
    answers = Answers(document_type="investment_statement", fields={name: {"value": value, "state": "correct"} for name, value in fields.items()},
                      rows=[{"description": "SYNTH MARKET ETF", "quantity": "10.5", "value_minor": 700000}, {"description": "Cash Sweep", "quantity": None, "value_minor": 300000}],
                      rows_state="correct", rows_complete=True)
    record = {**fields, "holdings": [{"name": "SYNTH MARKET ETF", "quantity": "10.5", "value_minor": 700000, "identifier": "SYMX"},
                                       {"name": "Cash Sweep", "quantity": None, "value_minor": 300000, "identifier": None}]}
    assert grade(answers, record)["document"]["perfect"] is True
    wrong = {**record, "holdings": [{**record["holdings"][0], "value_minor": 700001}, record["holdings"][1]]}
    rows = grade(answers, wrong)["rows"]
    assert (rows["matched"], rows["missing"], rows["extra"]) == (1, 1, 1)
    renamed = {**record, "holdings": [{**record["holdings"][0], "name": "Something else"}, record["holdings"][1]]}
    assert grade(answers, renamed)["rows"]["description_errors"] == 1


def investment_answers(rows, ending, state="correct"):
    fields = {"institution": "Synth Brokerage", "period_end": "2026-10-31", "currency": "USD", "ending_value_minor": ending}
    return Answers(document_type="investment_statement", fields={name: {"value": value, "state": state} for name, value in fields.items()},
                   rows=[{"description": "X", "quantity": quantity, "value_minor": value} for quantity, value in rows], rows_state="correct", rows_complete=True)


def test_cr1_5_the_investment_check_counts_every_placed_row_so_an_extra_placed_holding_breaks_it():
    """CR1-5 (FR-199, C2): expected 100, placed 100 and an extra 200, ending 100: every holding is exact but the placed values add up to 300, so the check does not hold."""
    from evals.graders import investment_table_reader

    answers = investment_answers([("1", 100)], 100)
    found = investment_table_reader([answers], [{"rows": [(100, "1", True), (200, None, False)], "accrued": None, "ending": 100, "unplaced": 0}])
    assert (found["exact"], found["left_out"], found["checkable"], found["checks_held"]) == (1, 0, 1, 0)


def test_cr1_6_a_split_file_in_review_counts_once_not_once_per_part():
    """CR1-6 (FR-199): `with_issues` counts files; a two-account file with both parts in review contributes 1, one with none 0, a run that published nothing None."""
    from evals.run import files_in_review

    two = {"segments": [{"review_status": "needs_review"}, {"review_status": "needs_review"}]}
    assert files_in_review(two) == 1 and files_in_review({"segments": [{"review_status": "verified"}, {"review_status": "needs_review"}]}) == 1
    assert files_in_review({"segments": [{"review_status": "verified"}, {"review_status": "verified"}]}) == 0 and files_in_review(None) is None


def test_the_investment_reader_counts_exact_holdings_checks_products_and_the_split_without_values():
    """FR-199: what the holding engine placed against the answers: exact holdings (a quantity where answered), left out, C2 checks, C1 products, files split and split right;
    a raising engine placed nothing; a file split into the wrong number of parts has no checks and no split right."""
    from evals.graders import investment_table_reader

    one = investment_answers([("10", 700000), (None, 300000)], 1000000)
    part = {"rows": [(700000, "10", True), (300000, None, False)], "accrued": None, "ending": 1000000, "unplaced": 1}
    assert investment_table_reader([one], [part]) == {"holdings": 2, "exact": 2, "left_out": 0, "checkable": 1, "checks_held": 1, "products_held": 1, "unplaced": 1,
                                                       "files_split": 0, "split_right": 0, "failed": False}
    # Accrued interest is added; a quantity that differs, or a missing row, is left out and the checks no longer hold.
    accrued = investment_answers([("10", 700000)], 712500)
    assert investment_table_reader([accrued], [{**part, "rows": [(700000, "10", True)], "accrued": 12500, "ending": 712500, "unplaced": 0}])["checks_held"] == 1
    assert investment_table_reader([accrued], [{**part, "rows": [(700000, "10.0", True)], "accrued": 12500, "unplaced": 0}]) | {} == {
        "holdings": 1, "exact": 0, "left_out": 1, "checkable": 1, "checks_held": 0, "products_held": 0, "unplaced": 0, "files_split": 0, "split_right": 0, "failed": False}
    # An answer that gives no quantity is exact on the value alone; an unchecked ending value is not checkable.
    assert investment_table_reader([investment_answers([(None, 5)], 5, "unchecked")], [{**part, "rows": [(5, "3", True)], "unplaced": 0}])["checkable"] == 0
    # Two accounts: split right when each part has its account's ending value.
    first, second = investment_answers([("1", 100)], 100), investment_answers([("2", 200)], 200)
    parts = [{"rows": [(100, "1", True)], "accrued": None, "ending": 100, "unplaced": 0}, {"rows": [(200, "2", True)], "accrued": None, "ending": 200, "unplaced": 0}]
    both = investment_table_reader([first, second], parts)
    assert (both["files_split"], both["split_right"], both["exact"], both["checks_held"], both["checkable"]) == (1, 1, 2, 2, 2)
    swapped = investment_table_reader([first, second], parts[::-1])
    assert (swapped["files_split"], swapped["split_right"], swapped["exact"]) == (1, 0, 0)
    one_part = investment_table_reader([first, second], [{"rows": [*parts[0]["rows"], *parts[1]["rows"]], "accrued": None, "ending": 300, "unplaced": 0}])
    assert (one_part["files_split"], one_part["split_right"], one_part["exact"], one_part["checks_held"]) == (1, 0, 2, 0)  # Every holding found, the file not split.
    failed = investment_table_reader([first], [], failed=True)
    assert failed == {"holdings": 1, "exact": 0, "left_out": 1, "checkable": 1, "checks_held": 0, "products_held": 0, "unplaced": None, "files_split": 0, "split_right": 0,
                      "failed": True}


def test_investment_guesses_are_counted_by_kind_and_right_when_the_values_chosen_equal_the_answers():
    """FR-199: the holding engine's guess kinds are counted for a statement's record and judged against the answers like the others; a kind the engine does not have is not."""
    from evals.run import grade_case

    answers = investment_answers([("10", 700000), (None, 300000)], 1000000)

    class Case:
        def stubs(self):
            return [answers]

    record = {"institution": "Synth Brokerage", "period_end": "2026-10-31", "currency": "USD", "ending_value_minor": 1000000,
              "holdings": [{"name": "X", "quantity": "10", "value_minor": 700000}, {"name": "X", "quantity": None, "value_minor": 300000}],
              "details": {"guesses": [{"kind": "cost_column"}, {"kind": "holdings_table"}, {"kind": "nothing_known"}]}}
    details = {}
    assert grade_case(Case(), answers, record, details)["document"]["perfect"] is True
    assert details["guesses"] == {"cost_column": {"made": 1, "right": 1}, "holdings_table": {"made": 1, "right": 1}}
    assert set(INVESTMENT_GUESS_KINDS) == {"value_column", "cost_column", "holdings_table", "unclassified_row"}
    details = {}
    grade_case(Case(), answers, {**record, "ending_value_minor": 1000001}, details)
    assert details["guesses"]["cost_column"] == {"made": 1, "right": 0}


def scripted_investments(corpus, local_model, tmp_path, files=INVESTMENT_FILES):
    """The model double for investment statement files (the four aligned ones unless `files`, a list of (index, choices), says otherwise) in the order a run reads them (case id
    order): what test_investment_engine_generator answers for each file from the generator's inputs (the numbers right), one reply per schema and account."""
    from evals import investment_pdf_layouts
    from test_investment_engine_generator import Generated

    made = {}
    for index, choices in files:
        made[hashlib.sha256(("synthetic:pdf:" + "|".join(aligned_investment(index, **choices)["lines"])).encode()).hexdigest()[:16]] = (index, choices)
    replies = {}
    for case_id in sorted(made):
        index, choices = made[case_id]
        layout = investment_pdf_layouts.make(INVESTMENT_SEED, index, **choices)
        reader = object.__new__(Generated)
        reader.evidence = read_original(corpus.case(case_id).original, tmp_path / ("read-" + case_id))
        reader.lines = evidence_lines(reader.evidence)
        reader.local_model = {"requests": []}
        reader.answer(layout, 0)
        for schema, found in reader.local_model["by_schema"].items():
            replies.setdefault(schema, []).extend(found)
    local_model["by_schema"] = replies
    return sorted(made)


def test_investment_tables_are_compared_and_the_holding_engine_reads_every_aligned_file_exactly(tmp_path, local_model):
    """FR-199 / SC-188: `evals.run.run` over the four aligned investment statement files (the model double answers from the generator's inputs) shows the holding engine
    alone; every holding is exact, its checks hold, the household file is split right, every guess is right and summary.json holds counts only."""
    from evals import investment_pdf_layouts

    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    chosen = scripted_investments(corpus, local_model, tmp_path)
    folder = run(corpus, config_for(local_model), case_ids=chosen, network_guard=False, echo=lambda _: None)
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sorted(line["case_id"] for line in lines) == chosen
    products = 0
    for line in lines:
        accounts = len(corpus.case(line["case_id"]).stubs())
        assert line["status"] == ("split" if accounts == 2 else "ok") and line["details"].get("split_miss", False) is False, line["details"]
        assert line["grades"]["document"]["perfect"] is True and case_pass(line), line["case_id"]
        engine = line["details"]["investment_tables"]["engine"]
        assert (engine["exact"], engine["left_out"], engine["checks_held"], engine["checkable"], engine["unplaced"], engine["failed"]) == (
            engine["holdings"], 0, accounts, accounts, 0, False), line["case_id"]
        assert (engine["files_split"], engine["split_right"]) == ((1, 1) if accounts == 2 else (0, 0)), line["case_id"]
        assert set(line["details"]["investment_tables"]) == {"engine"} and not {"bill_readers", "pay_readers", "receipt_tables"} & set(line["details"])
        products += engine["products_held"]
    # C1 products: the answers' holdings that print quantity, price and value, counted from the generator's inputs.
    expected = 0
    for index, choices in INVESTMENT_FILES:
        for account in investment_pdf_layouts.make(INVESTMENT_SEED, index, **choices).accounts:
            expected += sum(1 for row in account["printed"] if row["quantity"] is not None and row["price_text"] is not None)
    assert products == expected > 0
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert set(summary["investment_tables"]) == {"engine"} and "receipt_tables" not in summary and "bill_readers" not in summary
    engine = summary["investment_tables"]["engine"]
    assert set(engine) == {"documents", "holdings", "exact", "left_out", "checkable", "checks_held", "products_held", "with_issues", "unplaced", "failed", "files_split",
                           "split_right", "exact_share", "checks_share"}
    assert engine["documents"] == 4 and engine["holdings"] == engine["exact"] > 0 and engine["left_out"] == 0
    assert engine["checks_held"] == engine["checkable"] == 5 and engine["exact_share"] == engine["checks_share"] == 1.0 and engine["products_held"] == products
    assert (engine["files_split"], engine["split_right"], engine["unplaced"], engine["failed"]) == (1, 1, 0, 0)
    assert engine["with_issues"] == sum(line["details"]["investment_tables"]["engine"]["with_issues"] for line in lines)
    # Every guess is counted by kind (the holding engine's kinds are reported because the run read investment statements) and, on this corpus, right.
    assert set(summary["guesses"]) == set(GUESS_KINDS) | set(INVESTMENT_GUESS_KINDS)
    assert all(each["made"] == each["right"] for each in summary["guesses"].values())
    assert summary["fields"]["investment_statement"]["ending_value_minor"]["wrong"] == 0 and summary["strata"]["document_type"]["investment_statement"]["passed"] == 4
    # summary.json passes the allowlist and holds no description, ticker, amount, quantity or date of any file; report.md shows the engine's counts.
    text = (folder / "summary.json").read_text(encoding="utf-8")
    check_summary(json.loads(text))
    for case_id in chosen:
        for answers in corpus.case(case_id).stubs():
            assert all(isinstance(value, str) is False or value not in text for name, value in ((name, field.value) for name, field in answers.fields.items())
                       if name in ("institution", "period_end"))
            assert all(row["description"] not in text and not (row["quantity"] and f'"{row["quantity"]}"' in text) for row in answers.rows)
            assert str(answers.fields["ending_value_minor"].value) not in text
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "read by the holding engine (4 files" in report and "| Holding engine |" in report and "Guesses the engine made:" in report


def test_investment_comparison_leaves_out_scans_counts_a_failing_engine_and_suppresses_few_files(tmp_path, local_model, monkeypatch):
    """A photographed document has no investment tables; an engine that raises placed nothing and is counted; fewer than three files are suppressed in the summary."""
    corpus = Corpus(tmp_path / "synthetic")
    create_synthetic(corpus.root)
    others = [case.id for case in corpus.cases() if case.info.document_type == "bill" and case.info.source_kind == "scan"][:1]
    folder = run(corpus, config_for(local_model), case_ids=others, network_guard=False, echo=lambda _: None)
    assert all("investment_tables" not in json.loads(text)["details"] for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines())
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert "investment_tables" not in summary and "read by the holding engine" not in (folder / "report.md").read_text(encoding="utf-8")
    chosen = scripted_investments(corpus, local_model, tmp_path)
    folder = run(corpus, config_for(local_model), case_ids=chosen[:2], network_guard=False, echo=lambda _: None)
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]
    assert summary["investment_tables"] == {"suppressed": True} and summary["guesses"] == {"suppressed": True}

    def broken(*args, **kwargs):
        raise RuntimeError("injected engine fault")

    monkeypatch.setattr("evals.run.investment_tables.read", broken)
    folder = run(corpus, config_for(local_model), case_ids=chosen[:3], network_guard=False, echo=lambda _: None)
    readers = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["candidates"]["synthetic"]["investment_tables"]
    assert readers["engine"]["failed"] == 3 and readers["engine"]["exact"] == 0 and readers["engine"]["checks_held"] == 0
    assert readers["engine"]["holdings"] > 0 and readers["engine"]["left_out"] == readers["engine"]["holdings"]
