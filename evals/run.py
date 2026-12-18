"""Run candidate models over the corpus through the app's real pipeline, then grade and report.

  python -m evals.run --corpus P:\\EvalCorpus --config evals\\models.toml [--split test] [--repeat 1] [--case ID ...]
                      [--dry-run] [--keep-outputs] [--compare-schema] [--formats v7-lines,spans] [--capture-stages] [--vision-only] [--known-good]

Each case is read and extracted from its original exactly as the app does it (capture, reading, extraction), in a
throwaway library that is deleted afterwards, so no case sees another's accounts or merchants. Inference only on this
computer (evals/guard.py). Results stay in <corpus>/results/<run_id>/: results.jsonl, run.json, report.md, and
summary.json, the only file meant to be shared. --keep-outputs also writes outputs.jsonl, every model answer as
text (private: it holds the documents' contents). --dry-run checks the server, models and cases, then stops.
"""

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib

from home_manager.app.manager import Manager
from home_manager.core.jobs import Work
from home_manager.core.money import MoneyError, to_minor
from home_manager.documents import bill_split
from home_manager.documents.charge_tables import DUE_NOW, account_holder_of
from home_manager.documents.extraction import EXTRACTION_VERSION, cell_amount, holding_currency, line_amounts, paystub_columns
from home_manager.documents.layout_context import evidence_lines
from home_manager.documents.paystub_split import stub_parts
from home_manager.documents.pdf_reader import PDFResult, read_result
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.finance import bill_tables, investment_tables, paystub_tables, receipt_tables, statement_rows, statement_tables
from home_manager.finance.ledger import HouseholdConfig
from home_manager.library.scanner import ScanLimits
from home_manager.models.model_client import DEFAULT_TEMPERATURE, recording
from home_manager.models.residency import ensure_loaded
from home_manager.models.vision import DEFAULT_FORMAT, READING_FORMATS, VISION_VERSION, Sampling, VisionConfig, endpoint_url, reading_format

from .corpus import Corpus, write_json
from .decision import rules as decision_rules
from .graders import (
    bill_reader,
    failure_kind,
    grade,
    grade_receipt_tax,
    grade_stubs,
    guess_counts,
    investment_table_reader,
    pay_reader,
    receipt_reader,
    receipt_table_reader,
    split_is_right,
    table_reader,
)
from .guard import GuardError, check_server, install_network_guard
from .report import DONATED_SUFFIX
from .servers import (NO_SCHEMA, PROVIDERS, ROLES, case_scope, check_servers, lmstudio_servers, netloc, openai_servers, own_format, role_server, role_url,
                      roles_entry, server_lines)
from .servers import identity as server_identity
from .stages.capture import CaseCapture
from .stages.estimate import capture_lines
from .stages.measures import case_measures
from .stages.paths import Refusal, check_placement, check_variants, private_message
from .stages.seed import DonatedReading, KnownGood, NoDonatedReading, SeedRefused
from .stages.seed import extract as seeded_extraction
from .stages.truth import KNOWN_GOOD_SUFFIX

RUN_FORMAT = "home-manager-eval-run/1"
LABEL = re.compile(r"[A-Za-z0-9._:/@+-]{1,80}")
# A printed price with cents, also when a letter follows it ("3.95A", a tax code), which line_amounts leaves out as part of a label.
CENTS = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?!\d)")
CASE_TIMEOUT = 1800


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_config(path, vision_only=False, reasoning_only=False):
    """{base_url, timeout_seconds, sampling, candidates: [{name, vision, reasoning}]} from a models.toml.

    `vision_only` (specs/stage-replay-evals FR-30) accepts a candidate that names a vision model and no reasoning model; without it such a candidate is refused.
    `reasoning_only` (a reasoning replay, FR-06) accepts a candidate that names a reasoning model and no vision model: a replay calls no vision model.

    A candidate may also name a decision model (models/decisions.py) for the decisions task: decision (its model ID),
    decision_provider ("lmstudio", the default, or "systemone") and decision_url (default: the [server] base_url).
    A candidate with only a decision model runs the decisions task only.

    A candidate may also set, each only when it means to (docs/evals.md "Model servers"): vision_url and reasoning_url (default: the [server] base_url),
    vision_provider and reasoning_provider ("lmstudio", the default, or "openai"), vision_thinking and reasoning_thinking (true or false), temperature (0 to 2)
    and reading_format (a name in READING_FORMATS, `spotting` included). A candidate that sets none of them loads to the dict it always did."""
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    # Only the overrides set in [sampling]; the rest stay the app's own. A bad value raises ValueError.
    sampling = Sampling.model_validate(data.get("sampling", {})).model_dump()
    base_url = data.get("server", {}).get("base_url", "http://127.0.0.1:1234/v1")
    candidates = []
    for item in data.get("candidate", []):
        decision = item.get("decision", "")
        candidate = {"name": item.get("name") or item.get("reasoning") or decision or (item.get("vision", "") if vision_only else ""),
                     "vision": item.get("vision", ""), "reasoning": item.get("reasoning", "")}
        for key, value in candidate.items():
            if decision and key != "name" and value == "":
                continue  # A decision-only candidate.
            if vision_only and key == "reasoning" and value == "":
                continue  # A vision-only candidate: no reasoning model is read or called.
            if reasoning_only and key == "vision" and value == "":
                continue  # A reasoning replay's candidate: no vision model is read or called.
            if not isinstance(value, str) or not LABEL.fullmatch(value):
                raise ValueError(f"Candidate {key} must be a model ID or label of letters, digits and ._:/@+- (got {value!r}).")
        if decision:
            if not isinstance(decision, str) or not LABEL.fullmatch(decision):
                raise ValueError(f"Candidate decision must be a model ID of letters, digits and ._:/@+- (got {decision!r}).")
            provider = item.get("decision_provider", "lmstudio")
            if provider not in ("lmstudio", "systemone"):
                raise ValueError(f"Candidate decision_provider must be lmstudio or systemone (got {provider!r}).")
            candidate.update(decision=decision, decision_provider=provider, decision_url=item.get("decision_url", base_url))
        candidate.update(server_settings(candidate["name"], item))
        candidates.append(candidate)
    if not candidates:
        raise ValueError("The config lists no [[candidate]] with a vision and a reasoning model.")
    check_names(candidates)
    check_one_provider_per_url(base_url, candidates)
    return {"base_url": base_url, "timeout_seconds": int(data.get("run", {}).get("case_timeout_seconds", CASE_TIMEOUT)), "sampling": sampling,
            "decision": decision_rules(data.get("decision")), "candidates": candidates}


def server_settings(name, item):
    """The keys of a [[candidate]] that name its servers, thinking, temperature and reading format (docs/evals.md "Model servers"), checked, and only those it sets.
    A ValueError names the candidate and the key."""
    found = {}
    for role in ROLES:
        if f"{role}_url" in item:
            value = item[f"{role}_url"]
            try:
                if not isinstance(value, str):
                    raise ValueError(value)
                found[f"{role}_url"] = endpoint_url(value)
            except ValueError:
                raise ValueError(f"Candidate {name}: {role}_url must be a loopback model server of the form http://127.0.0.1:PORT/v1 (got {value!r}).") from None
        if f"{role}_provider" in item:
            value = item[f"{role}_provider"]
            if not isinstance(value, str) or value not in PROVIDERS:
                raise ValueError(f"Candidate {name}: {role}_provider must be {' or '.join(PROVIDERS)} (got {value!r}).")
            found[f"{role}_provider"] = value
        if f"{role}_thinking" in item:
            value = item[f"{role}_thinking"]
            if not isinstance(value, bool):
                raise ValueError(f"Candidate {name}: {role}_thinking must be true or false (got {value!r}).")
            found[f"{role}_thinking"] = value
    if "temperature" in item:
        value = item["temperature"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Candidate {name}: temperature must be a number from 0 to 2 (got {value!r}).")
        try:
            Sampling(temperature=value)  # The range check the run's own [sampling] gets.
        except ValueError:
            raise ValueError(f"Candidate {name}: temperature must be a number from 0 to 2 (got {value!r}).") from None
        found["temperature"] = value
    if "reading_format" in item:
        value = item["reading_format"]
        if not isinstance(value, str) or value not in READING_FORMATS:  # An array or table is unhashable: refuse it before the membership test.
            raise ValueError(f"Candidate {name}: reading_format must be one of: {', '.join(READING_FORMATS)} (got {value!r}).")
        found["reading_format"] = value
    return found


def check_names(candidates):
    """Candidate names must be different, and still are once `--formats` has made its variants (an own-format candidate named like another's variant is refused)."""
    if len({candidate["name"] for candidate in candidates}) != len(candidates):
        raise ValueError("Candidate names must be different.")


def check_one_provider_per_url(base_url, candidates):
    """One URL has one provider in a run (specs/eval-model-servers FR-01): `[server] base_url`, every `lmstudio` role URL and every `lmstudio` decision URL are LM Studio,
    so an `openai` role may not name any of them. URLs are compared by host and port, as the residency code does; one `endpoint_url` refuses is left to the guard."""
    lmstudio = {netloc(base_url)}
    for candidate in candidates:
        for role in ROLES:
            if candidate.get(role) and candidate.get(f"{role}_provider", "lmstudio") == "lmstudio":
                lmstudio.add(netloc(role_url(candidate, role, base_url)))
        if candidate.get("decision") and candidate.get("decision_provider") == "lmstudio":
            lmstudio.add(netloc(candidate["decision_url"]))
    lmstudio.discard(None)
    for candidate in candidates:
        for role in ROLES:
            if candidate.get(role) and candidate.get(f"{role}_provider") == "openai":
                url = role_url(candidate, role, base_url)
                if netloc(url) in lmstudio:
                    key = f"{role}_url" if f"{role}_url" in candidate else f"{role}_provider"
                    raise ValueError(f"Candidate {candidate['name']}: {key} is {url}, an LM Studio server of this config, so its {role}_provider cannot be openai. "
                                     "One URL has one provider: use another port for the openai server.")


def schema_variants(candidates):
    """docs/evals.md: each candidate twice, as configured and with the JSON schema only in the prompt (the server
    enforces nothing), to measure how well each model keeps to the format unaided. A spotting candidate sends no schema, so it has no such variant."""
    return [variant for candidate in candidates
            for variant in ((candidate,) if candidate.get("reading_format") == "spotting"
                            else (candidate, {**candidate, "name": candidate["name"] + NO_SCHEMA, "schema_enforced": False}))]


# The formats --formats accepts (docs/evals.md "Reading formats"): `spotting` is set per candidate, never as a variant.
VARIANT_FORMATS = ("v7-lines", "v6-text", "layout-text", "spans")
SPOTTING_PER_CANDIDATE = "The spotting format is set per candidate (reading_format = \"spotting\" in models.toml), not by --formats."


def check_formats(names):
    """The reading formats named by --formats, as a list: ValueError naming the known ones when a name is unknown or repeated, or when it is `spotting`.
    Called first by both runners, before the guard and any contact with the server."""
    names = list(names or [])
    known = ", ".join(VARIANT_FORMATS)
    if "spotting" in names:
        raise ValueError(f"{SPOTTING_PER_CANDIDATE} Choose from: {known}.")
    unknown = [name for name in names if name not in VARIANT_FORMATS]
    if unknown:
        raise ValueError(f"Unknown reading formats: {', '.join(repr(name) for name in unknown)}. Choose from: {known}.")
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ValueError(f"Name each reading format once (repeated: {', '.join(repeated)}). Choose from: {known}.")
    return names


def format_variants(candidates, formats):
    """docs/evals.md "Reading formats": each candidate once per format, named `<name>@<format>`. Variants are compared, never ranked.
    A candidate with a reading format of its own (docs/evals.md "Model servers") runs once, under its own name and format."""
    if not formats:
        return candidates
    return [variant for candidate in candidates
            for variant in ([candidate] if "reading_format" in candidate
                            else [{**candidate, "name": f"{candidate['name']}@{name}", "reading_format": name} for name in formats])]


def candidate_format(candidate):
    """The reading format a candidate's reads use: the one its variant names, else the app's own."""
    return candidate.get("reading_format", DEFAULT_FORMAT)


def candidate_prompt_version(candidate):
    return READING_FORMATS[candidate_format(candidate)]


def format_context(candidate):
    """Read under the candidate's format only when it has one; otherwise nothing is selected and the app reads as it does."""
    return reading_format(candidate["reading_format"]) if candidate.get("reading_format") else nullcontext()


def candidate_sampling(candidate, sampling):
    """The run's sampling with a schema variant's override and the candidate's own `temperature` (FR-08), which both roles' requests then send. The judge keeps the run's."""
    return {**(sampling or {}), **({"temperature": candidate["temperature"]} if "temperature" in candidate else {}),
            **({"schema_enforced": False} if candidate.get("schema_enforced") is False else {})}


def candidate_sampling_of(candidate, config):
    """What every request of the candidate's variant sends: the stage index's `sampling`, with each role's thinking setting when the candidate sets one (FR-07)."""
    sampling = effective_sampling(candidate_sampling(candidate, config.get("sampling")))
    thinking = {role: candidate.get(f"{role}_thinking") for role in ROLES}
    return {**sampling, "thinking": thinking} if any(value is not None for value in thinking.values()) else sampling


def effective_sampling(sampling):
    """What every request of the run sends, for run.json and the summary."""
    return {"temperature": sampling.get("temperature", DEFAULT_TEMPERATURE), "seed": sampling.get("seed"),
            "schema_enforced": sampling.get("schema_enforced", True)}


def refuse(*_args, **_kwargs):
    raise GuardError("Evals never fetch from the web.")


def identity(base_url, model):
    """The model's server-reported identity, with the metadata worth reporting; unknown when the server does not say. An LM Studio server's; the identity of a model on
    a role server is `evals.servers.identity`."""
    return server_identity(base_url, "lmstudio", model)


def candidate_roles_identity(candidate, base_url):
    """run.json `identity` of a candidate: each role that names a model, identified on its own role server."""
    return {role: server_identity(*role_server(candidate, role, base_url), candidate[role]) if candidate[role] else {} for role in ROLES}


def candidate_run_sampling(candidate, config):
    """run.json `sampling` of a candidate (FR-06): the run's effective sampling with the candidate's own `temperature` applied."""
    return effective_sampling({**(config.get("sampling") or {}), **({"temperature": candidate["temperature"]} if "temperature" in candidate else {})})


def telemetry(runs):
    usable = [run for run in runs if run.get("status") == "succeeded"]
    return {"model_calls": len(runs), "model_ms": round(sum(run.get("total_ms") or 0 for run in runs)),
            "prompt_tokens": sum(run.get("prompt_tokens") or 0 for run in usable), "completion_tokens": sum(run.get("completion_tokens") or 0 for run in usable)}


def attempt_counts(attempts):
    return {"calls": len(attempts), "follow_ups": sum(attempt["follow_up"] for attempt in attempts),
            "failed": sum(attempt["status"] == "failed" for attempt in attempts),
            "truncated": sum(attempt["finish_reason"] == "length" for attempt in attempts)}


def completion_tokens(attempts):
    """{"completion": tokens the server reported, "partial": True when an attempt reported none} (a failed attempt's stream stats are dropped)."""
    known = [(attempt.get("metrics") or {}).get("completion_tokens") for attempt in attempts]
    return {"completion": sum(count for count in known if isinstance(count, int)), "partial": any(not isinstance(count, int) for count in known)}


def budget_retried(attempts):
    """True when an attempt was sent with the larger 16,384-token budget: an answer ran out at 8,192 and was asked for again."""
    return any((attempt.get("params") or {}).get("max_tokens") == 16384 for attempt in attempts)


def run_case(case, candidate, base_url, timeout=CASE_TIMEOUT, sampling=None, capture=None, vision_only=False, seed=None, servers=None):
    """One case through capture, reading and extraction in a throwaway library, with every model attempt recorded.

    Returns (status, record, details, outputs). details counts each stage's attempts and correction turns, names the
    failure kind of a stage that failed, and says whether the model's first answers were all valid. outputs holds every
    answer's text, for --keep-outputs only. `capture` (a stages.capture.CaseCapture) copies each stage out of the library before it is deleted.
    `vision_only` configures no reasoning model, so the app publishes the reading and never extracts (FR-30).
    `seed` (stages.seed.SavedReading or KnownGood) puts a reading in the library instead of reading the document: no vision model is configured and the app's own
    extraction runs on it (reasoning replays and known-good inputs, FR-06, FR-20).
    `servers` is `(lmstudio URLs, openai URLs)` of the whole run (evals.servers); unset, those of this candidate alone. The case runs in `servers.case_scope`: before a request to an
    `openai` server every LM Studio server is emptied, and when one cannot be the case is `load_fail` (FR-04, FR-05), its details `failure` and the first 300 characters of the
    error, which name that server and no document.
    """
    attempts = []
    lmstudio, openai = servers or (lmstudio_servers({"base_url": base_url}, [candidate]), openai_servers([candidate]))
    with recording(attempts.append), case_scope(candidate, lmstudio, openai) as emptying:
        status, record, details = pipeline(case, candidate, base_url, timeout, sampling or {}, attempts, capture, vision_only, seed)
    if emptying.failure:
        return "load_fail", None, {"failure": "load_fail", "error": emptying.failure[:300]}, []
    stages = {stage: [attempt for attempt in attempts if attempt["task"] == stage] for stage in ("transcription", "extraction")}
    details["attempts"] = {stage: attempt_counts(items) for stage, items in stages.items() if items}
    details["budget_retry"] = budget_retried(stages["transcription"])
    if status in ("ok", "split"):
        details["first_try_valid"] = not any(attempt["follow_up"] for attempt in attempts)
    elif details.get("failure") in ("parse_fail", "schema_fail", "validator_fail", "truncated"):
        details["first_try_valid"] = False
    else:
        details["first_try_valid"] = None  # The model never gave a usable answer to judge (server, load or timeout).
    outputs = [{"task": attempt["task"], "follow_up": attempt["follow_up"], "finish_reason": attempt["finish_reason"], "text": attempt["text"]}
               for attempt in attempts]
    return status, record, details, outputs


def table_readers(case, answers, evidence):
    """docs/evals.md "The two table readers": for a native-PDF bank or card statement whose row list the donor confirmed complete, the old
    reader (`statement_rows.rebuild`, which reads through `pdf_import.analyze_legacy`) and the table engine (`statement_tables.read`) each
    read the saved reading, given the statement's own currency and period, as Record gives them from the model's summary. Neither uses a
    model, so these counts measure the readers and nothing else. None when the case is not such a statement."""
    kind = case.info.document_type
    if (kind not in ("bank_statement", "credit_card_statement") or case.info.source_kind != "native_pdf" or not isinstance(evidence, PDFResult)
            or not answers.rows_complete or answers.rows is None):
        return None
    given = {name: answers.fields[name].value if answers.fields[name].state != "unchecked" else None for name in ("currency", "period_start", "period_end")}
    currency = given["currency"] or case.info.home_currency or "USD"
    statement_type = "credit_card" if kind == "credit_card_statement" else "bank"
    out = {}
    for reader in ("legacy", "engine"):
        unplaced = None
        try:
            if reader == "legacy":
                rebuild = statement_rows.rebuild(evidence, statement_type=statement_type, period_start=given["period_start"],
                                                 period_end=given["period_end"], currency=currency)
            else:
                period = (given["period_start"], given["period_end"]) if given["period_start"] and given["period_end"] else None
                reading = statement_tables.read(evidence, statement_type=statement_type, currency=currency, fallback_period=period)
                rebuild, unplaced = reading.as_rebuild(), len(reading.unplaced)
            if not rebuild.available:
                return None
            out[reader] = table_reader(answers, rebuild, unplaced)
        except Exception:  # A reader that raises recorded nothing; that is a result, not a stop.
            out[reader] = table_reader(answers, None, failed=True)
    return out


def minor(text, currency):
    """A printed amount as minor units, signed as printed; None when it is not an amount."""
    try:
        return to_minor(str(text), currency)
    except (MoneyError, ArithmeticError, ValueError):
        return None


def cell_minor(row, column, currency):
    """The amount in a row's cell at `column`, in minor units; None when there is no such cell or no single amount in it."""
    if column is None or column >= len(row.cells):
        return None
    printed = cell_amount(row.cells[column])
    return minor(printed, currency) if printed else None


def pay_rows(tables, currency):
    """What a reader placed of a pay stub file: (label, this period, year to date) in minor units for each row of its tables, in the order printed. A
    table whose this-period and year-to-date columns can't be told (paystub_columns is None) places no value; a total is no pay line."""
    found = []
    for table in tables:
        columns = paystub_columns(table) or (None, None)
        for row in table.rows:
            if getattr(row, "total", False) or not row.cells:
                continue
            found.append((row.cells[0].quote, *(cell_minor(row, column, currency) for column in columns)))
    return found


def pay_readers(case, stubs, evidence):
    """docs/evals.md "The two table readers": for a native-PDF pay stub whose pay lines the donor confirmed complete, the pay engine
    (`paystub_tables.read`, whose columns are decided from the printed numbers) reads the saved reading, with no model. Its file split
    (`paystub_split.stub_parts`) is the rule Record uses. None when the case is not such a pay stub."""
    if (case.info.document_type != "paystub" or case.info.source_kind != "native_pdf" or not isinstance(evidence, PDFResult)
            or any(not answers.rows_complete or answers.rows is None for answers in stubs)):
        return None
    first = stubs[0].fields["currency"]
    currency = (first.value if first.state != "unchecked" else None) or case.info.home_currency or "USD"
    lines = [line for line in evidence_lines(evidence) if line.text.strip()]
    def printed(first, last):
        return {minor(amount, currency) for line in lines[first:last] for amount in line_amounts(line.text)}
    try:
        pay = paystub_tables.read(evidence)
        rows, unplaced = pay_rows(pay.adapted, currency), len(pay.unplaced)
        try:
            right = split_is_right(stubs, [printed(first, last) for first, last in stub_parts(lines)])
        except Exception:  # A split that raises is a split missed, not a stop.
            right = False
        return {"engine": pay_reader(stubs, rows, right, unplaced)}
    except Exception:  # An engine that raises placed nothing; that is a result, not a stop.
        return {"engine": pay_reader(stubs, [], False, failed=True)}


def bill_rows(tables, currency):
    """What the bill engine placed: the charge amount of each row of its charge tables, in minor units as printed, in the order printed. A table whose charge
    column can't be told places no value; a total is no charge line."""
    found = []
    for table in tables:
        column = next((number for number, role in table.roles.items() if role == "charge"), None)
        for row in table.rows:
            if getattr(row, "total", False) or not row.cells:
                continue
            value = cell_minor(row, column, currency)
            if value is not None:
                found.append(value)
    return found


def total_counts(lines, found, anchors, bills, currency):
    """specs/bill-total-and-account-holder FR-149: per bill (part of the split), whether it prints an account-name line (`account_holder_read`) and a due-now line
    (`due_now`), and of the latter, whether the answer's amount due is the total the reading settles on (`amount_due_total`: FR-142 (a) a printed amount due,
    else (b) previous balance - payments + new charges, else the new charges, else the due-now amount). Counts of bills only: no name, label, amount or date."""
    out = {"account_holder_read": 0, "due_now": 0, "amount_due_total": 0}
    for (first, last), answers in zip(found, bills):
        part = lines[first:last]
        out["account_holder_read"] += any(account_holder_of(line.text) for line in part)
        kinds = {}
        for line in part:
            for kind, value in {*([own] if (own := bill_split.anchor_of(line)) else []), *anchors.get(line.id, [])}:
                kinds.setdefault(kind, set()).add(value)
        if DUE_NOW not in kinds:
            continue
        out["due_now"] += 1
        wanted = answers.fields["amount_due_minor"]
        if wanted.state == "unchecked" or not isinstance(wanted.value, int):
            continue
        as_minor = lambda values: {to_minor(format(value, "f"), currency) for value in values}  # noqa: E731
        if kinds.get("amount_due"):
            settled = as_minor(kinds["amount_due"])
        elif len(kinds.get("previous_balance", ())) == 1 and len(kinds.get("payments", ())) == 1 and len(kinds.get("new_charges", ())) == 1:
            settled = {next(iter(as_minor(kinds["previous_balance"]))) - abs(next(iter(as_minor(kinds["payments"])))) + next(iter(as_minor(kinds["new_charges"])))}
        else:
            settled = as_minor(kinds.get("new_charges") or kinds[DUE_NOW])
        out["amount_due_total"] += wanted.value in settled
    return out


def bill_readers(case, bills, evidence):
    """docs/evals.md "The two table readers": for a native-PDF bill with a text page whose charge lines the donor confirmed complete, the bill engine
    (`bill_tables.read`, whose columns are decided from the printed numbers) reads the saved reading, with no model. Its file split
    (`bill_split.bill_parts` with the engine's anchors) is the rule Record uses. None when the case is not such a bill; image bills are not counted."""
    if (case.info.document_type != "bill" or case.info.source_kind != "native_pdf" or not isinstance(evidence, PDFResult)
            or not any(page.method == "embedded_text" and page.layout is not None for page in evidence.pages)
            or any(not answers.rows_complete or answers.rows is None for answers in bills)):
        return None
    first = bills[0].fields["currency"]
    currency = (first.value if first.state != "unchecked" else None) or case.info.home_currency or "USD"
    lines = [line for line in evidence_lines(evidence) if line.text.strip()]
    if invoice_file(lines):  # An invoice is read by the item engine (`receipt_table_readers`), not the bill engine.
        return None
    def printed(first, last):
        return {minor(amount, currency) for line in lines[first:last] for amount in line_amounts(line.text)}
    try:
        engine = bill_tables.read(evidence)
        rows, unplaced = bill_rows(engine.adapted, currency), len(engine.reading.unplaced)
        totals = None
        try:
            anchors = bill_tables.split_anchors(engine)
            found = bill_split.bill_parts(lines, anchors)
            parts, reasons = [printed(first, last) for first, last in found.parts], len(found.reasons)
        except Exception:  # A split that raises is a split missed (the app reads the file as one bill with a review reason), not a stop.
            parts, reasons = [], 1
        else:
            try:
                totals = total_counts(lines, found.parts, anchors, bills, currency)
            except Exception:  # Counting the totals never costs the file its comparison.
                totals = None
        return {"engine": bill_reader(bills, rows, parts, reasons, unplaced, totals=totals)}
    except Exception:  # An engine that raises placed nothing; that is a result, not a stop.
        return {"engine": bill_reader(bills, [], [], 0, failed=True)}


def invoice_file(lines):
    """Whether a bill file prints an invoice-number key line, which makes it an invoice file (the app's own test, documents/extraction.py `bill_parts`, D-P3)."""
    return any((key := bill_split.key_of(line, True)) is not None and key.kind == "invoice_number" for line in lines)


def item_amounts(items, currency, invoice):
    """What the item engine placed of a text-PDF receipt or invoice, in minor units as printed: (the line total of each item row, in the order printed; the amount of
    each summary line Record also records as a line of its own: a summary charge and, for an invoice, an order discount and tax). A row of a table with no
    line-total column places nothing; a worked-out line total is its product."""
    rows, charges = [], []
    for table, found in zip(items.reading.tables, items.roles):
        column = receipt_tables.line_total_column(found)
        for row in table.rows:
            token, worked = row.amounts.get(column), items.worked.get(f"{table.id}-row-{row.row}")
            value = worked.product if worked is not None else receipt_tables.signed(token, receipt_tables.money_off_label(row)) if receipt_tables.numeric(token) else None
            if value is not None and (amount := minor(format(value, "f"), currency)) is not None:
                rows.append(amount)
    kinds = ("summary_charge", "order_discount", "tax") if invoice else ("summary_charge",)
    for anchor in items.reading.anchors:
        if anchor.kind in kinds and receipt_tables.numeric(anchor.token) and (amount := minor(format(receipt_tables.magnitude(anchor.token), "f"), currency)) is not None:
            charges.append(amount)
    return rows, charges


def receipt_table_readers(case, documents, evidence):
    """docs/evals.md "The two table readers": for a native-PDF receipt or invoice with a text page whose lines the donor confirmed complete, the item engine
    (`receipt_tables.read`, whose columns are decided from the printed numbers) reads the saved reading, with no model. An invoice file's split (`bill_split.bill_parts`
    with the item and bill engines' anchors) is the rule Record uses. None when the case is not such a file; photographed receipts and invoices are not counted."""
    if (case.info.document_type not in ("receipt", "bill") or case.info.source_kind != "native_pdf" or not isinstance(evidence, PDFResult)
            or not any(page.method == "embedded_text" and page.layout is not None for page in evidence.pages)
            or any(not answers.rows_complete or answers.rows is None for answers in documents)):
        return None
    lines = [line for line in evidence_lines(evidence) if line.text.strip()]
    invoice = invoice_file(lines)
    if (case.info.document_type == "bill") != invoice:
        return None
    first = documents[0].fields["currency"]
    currency = (first.value if first.state != "unchecked" else None) or case.info.home_currency or "USD"
    def printed(first, last):
        return {minor(amount, currency) for line in lines[first:last] for amount in line_amounts(line.text)}
    try:
        items = receipt_tables.read(evidence, currency)
        rows, charges = item_amounts(items, currency, invoice)
        unplaced, parts = len(items.reading.unplaced), None
        if invoice:
            try:
                anchors = {line_id: list(found) for line_id, found in bill_tables.split_anchors(bill_tables.read(evidence)).items()}
                for line_id, extra in receipt_tables.split_anchors(items).items():
                    anchors.setdefault(line_id, []).extend(extra)
                found = bill_split.bill_parts(lines, anchors, invoice=True)
                parts = [printed(first, last) for first, last in found.parts]
            except Exception:  # A split that raises is a split missed (the app reads the file as one invoice with a review reason), not a stop.
                parts = []
        return {"engine": receipt_table_reader(documents, rows, charges, parts, unplaced, invoice=invoice)}
    except Exception:  # An engine that raises placed nothing; that is a result, not a stop.
        return {"engine": receipt_table_reader(documents, [], [], failed=True, invoice=invoice)}


def investment_part(held, currency):
    """What the holding engine placed of one account of a text-PDF investment statement, in the shape `investment_table_reader` takes: each holding as (value in minor
    units as printed, quantity as printed or None, whether quantity x price agrees with the value within the price's rounding), the cash printed apart as one more
    holding, accrued interest and the ending value in minor units, and how many lines it left unplaced. Rows of a table with no value cell place nothing."""
    exponent = investment_tables.minor_of(currency)
    as_minor = lambda value: minor(format(value, "f"), currency)  # noqa: E731
    rows = []
    for table, roles in zip(held.reading.tables, held.roles):
        column = {role: column for column, role in roles.roles.items() if role in ("quantity", "price", "value")}
        for row in table.rows:
            token = row.cells.get(column.get("value"))
            if token is None or (value := as_minor(investment_tables.signed(token))) is None:
                continue
            quantity, price = row.cells.get(column.get("quantity")), row.cells.get(column.get("price"))
            product = (quantity is not None and price is not None and investment_tables.row_kind(
                investment_tables.signed(quantity), investment_tables.signed(price), investment_tables.places_of(price), investment_tables.signed(token), exponent) is not None)
            rows.append((value, quantity.text if quantity is not None else None, product))
    if held.cash_apart is not None and (cash := investment_tables.value_of(held.cash_apart, held.summary.periods)) is not None and (value := as_minor(cash)) is not None:
        rows.append((value, None, False))
    accrued, ending = held.summary.accrued_value, held.summary.ending_value
    return {"rows": rows, "accrued": as_minor(accrued) if accrued is not None else None, "ending": as_minor(ending) if ending is not None else None,
            "unplaced": len(held.reading.unplaced)}


def investment_table_readers(case, statements, evidence):
    """docs/evals.md "The two table readers": for a native-PDF investment statement with a text page whose holdings the donor confirmed complete (a synthetic case: a donation
    offers no investment statement), the holding engine (`investment_tables.read`, whose columns are decided from the printed numbers; then `account_parts` and each part read
    on its own lines, as Record does) reads the saved reading, with no model. None when the case is not such a file; scanned and photographed statements are not counted."""
    if (case.info.document_type != "investment_statement" or case.info.source_kind != "native_pdf" or not isinstance(evidence, PDFResult)
            or not any(page.method == "embedded_text" and page.layout is not None for page in evidence.pages)
            or any(not answers.rows_complete or answers.rows is None for answers in statements)):
        return None
    first = statements[0].fields["currency"]
    currency = (first.value if first.state != "unchecked" else None) or case.info.home_currency or "USD"
    lines = [line for line in evidence_lines(evidence) if line.text.strip()]
    try:
        whole = investment_tables.read(evidence, currency)
        found = investment_tables.account_parts(whole, lines)
        parts = []
        for part in found.parts:  # Each part is judged by its own currency, as Record reads it (A4: one currency per account, CR1-4).
            ids = investment_tables.part_line_ids(lines, part)
            own = holding_currency([line for line in lines if line.id in set(ids)], case.info.home_currency, whole) or currency
            parts.append(investment_part(investment_tables.for_lines(whole, ids, currency=own), own))
        return {"engine": investment_table_reader(statements, parts)}
    except Exception:  # An engine that raises placed nothing; that is a result, not a stop.
        return {"engine": investment_table_reader(statements, [], failed=True)}


def receipt_readers(case, answers, evidence):
    """docs/evals.md "Receipt items on their printed row": for a receipt whose items the donor checked, whether the reading kept each item's name and
    amount on one line. It reads the saved reading's lines, with no model, so under --formats it compares the formats. None when the case is not such a
    receipt."""
    if case.info.document_type != "receipt" or evidence is None or answers.rows_state == "unchecked" or not answers.rows:
        return None
    given = answers.fields["currency"]
    currency = (given.value if given.state != "unchecked" else None) or case.info.home_currency or "USD"
    try:
        lines = []
        for line in evidence_lines(evidence):
            printed = [format(amount, "f") for amount in line_amounts(line.text)] + CENTS.findall(line.text or "")
            lines.append((line.text or "", {abs(value) for value in (minor(text.replace(",", ""), currency) for text in printed) if value is not None}))
        return receipt_reader(answers.rows, lines)
    except Exception:  # Lines that can't be counted are a result, not a stop.
        return receipt_reader(answers.rows, [], failed=True)


def review_count(publication):
    """How many pay stubs or bills of an extraction run were sent to review: published and not counted automatically (a stub rejected as a duplicate or
    VOID is not). None when the run published nothing."""
    if not isinstance(publication, dict):
        return None
    statuses = [segment.get("review_status") for segment in publication["segments"]] if publication.get("segments") else [publication.get("review_status")]
    return sum(status not in ("verified", "rejected") for status in statuses)


def files_in_review(publication):
    """1 when any part of the run's file was sent to review, else 0: a file counts once, whatever number of parts the split made (FR-199). None when the run published nothing."""
    count = review_count(publication)
    return None if count is None else int(count > 0)


def grade_case(case, answers, record, details):
    """The case's grades. A pay stub or bill file's records (a list, one per stub or bill) are graded one at a time against `Case.stubs` and merged; a
    different count than the file has is a split miss. Its guesses are counted by kind in `details`."""
    if not isinstance(record, list):
        grades = grade(answers, record)
        if record is not None and answers.tax is not None:
            details["receipt_tax"] = grade_receipt_tax(answers, record)
        guesses = guess_counts([record], [grades])  # A receipt read by the item engine: its guesses, right when the values it chose equal the answers.
        if guesses:
            details["guesses"] = guesses
        return grades
    grades, each = grade_stubs(case.stubs(), record)
    details["split_miss"] = each is None
    guesses = guess_counts(record, each)
    if guesses:
        details["guesses"] = guesses
    return grades


def pipeline(case, candidate, base_url, timeout, sampling, attempts, capture=None, vision_only=False, seed=None):
    """Capture, reading and extraction for one case. Returns (status, record, details). `capture` is handed the library before it is closed.
    `vision_only`: the reasoning model is left empty, which the app reads as "do not extract" (`Manager.extract_batch`).
    `seed`: no vision model is configured and the inbox queues no reading; the seed publishes its reading and the app's extraction runs on it."""
    def failed(status, stage, run, details):
        error = run.get("error") or ""
        kind = failure_kind(error, [attempt for attempt in attempts if attempt["task"] == stage])
        return status, None, {**details, "failure": kind, "error": error[:300]}

    with tempfile.TemporaryDirectory(prefix="hm-eval-") as temporary:
        root = Path(temporary)
        manager = Manager(root / "control", ScanLimits(stability_seconds=0))
        try:
            manager.rate_fetch = manager.price_fetch = refuse
            manager.configure(str(root / "library"))
            manager.configure_vision(VisionConfig(base_url=role_url(candidate, "vision", base_url), model="" if seed else candidate["vision"],
                                                  organize_after_scan=seed is None, **sampling))
            manager.configure_reasoning(ReasoningConfig(base_url=role_url(candidate, "reasoning", base_url), model="" if vision_only else candidate["reasoning"], **sampling))
            manager.configure_household(HouseholdConfig(home_currency=case.info.home_currency, auto_identify_items=False,
                                                        fetch_exchange_rates=False, fetch_crypto_prices=False))
            shutil.copyfile(case.original, manager.store.library.inbox / ("document" + case.original.suffix))
            started = time.monotonic()
            manager.start_inbox()
            try:
                manager.future.result(timeout=timeout)
            except TimeoutError:
                manager.cancel()  # Stops the model request; close() then waits for the queues to finish.
                return "timeout", None, {"wall_seconds": round(time.monotonic() - started, 1)}
            wall = round(time.monotonic() - started, 1)
            documents = manager.store.documents()["items"]
            if not documents:
                return "not_captured", None, {"wall_seconds": wall}
            document = documents[0]
            if seed is not None:  # The reading is the seed's; the app's own extraction runs on it.
                run_id = seed.publish(manager, document, base_url)
                try:
                    seeded_extraction(manager, document["id"], run_id, timeout)
                except TimeoutError:
                    manager.cancel()
                    return "timeout", None, {"wall_seconds": round(time.monotonic() - started, 1)}
                wall = round(time.monotonic() - started, 1)
            readings = manager.receipts.history(document["id"])
            if not readings:
                return "not_read", None, {"wall_seconds": wall}
            reading = manager.receipts.get(readings[0]["id"])
            details = {"wall_seconds": wall, "reading": telemetry(reading["model_runs"])}
            if isinstance(seed, KnownGood):  # Counts: text-PDF pages read, and how many of them were read from the truth lines (FR-20).
                details["known_good"] = {"text_pages": seed.pages, "from_truth": seed.from_truth}
            if reading["status"] not in ("succeeded", "partial"):
                return failed("read_failed", "transcription", reading, details)
            evidence = read_result(reading["result"]) if reading["result"] else None
            readers = table_readers(case, case.answers(), evidence)
            if readers:
                details["table_readers"] = readers
            pay = pay_readers(case, case.stubs(), evidence) if case.info.document_type == "paystub" else None
            if pay:
                details["pay_readers"] = pay
            billed = bill_readers(case, case.stubs(), evidence) if case.info.document_type == "bill" else None
            if billed:
                details["bill_readers"] = billed
            tabled = receipt_table_readers(case, case.stubs(), evidence)
            if tabled:
                details["receipt_tables"] = tabled
            invested = investment_table_readers(case, case.stubs(), evidence)
            if invested:
                details["investment_tables"] = invested
            items = receipt_readers(case, case.answers(), evidence)
            if items:
                details["receipt_rows"] = items
            with manager.store.connection() as db:
                row = db.execute("SELECT id FROM extraction_runs WHERE document_id=? ORDER BY created_at DESC LIMIT 1", (document["id"],)).fetchone()
            if row is None:
                return "not_extracted", None, details
            extraction = manager.extractions.get(row["id"])
            details["extraction"] = telemetry(extraction["model_runs"])
            if extraction["status"] != "succeeded":
                return failed("extract_failed", "extraction", extraction, details)
            result = extraction["result"] or {}
            details["predicted_type"] = (result.get("classification") or {}).get("document_type")
            listed = case.info.document_type in ("paystub", "bill", "investment_statement")
            for readers in (pay, billed, tabled):
                if readers:
                    readers["engine"]["to_review"] = review_count(extraction.get("publication"))
            if invested:
                invested["engine"]["with_issues"] = files_in_review(extraction.get("publication"))
            if result.get("segments"):  # A pay stub or bill file is graded one at a time (grade_case); any other split document by its first part.
                records = [(segment or {}).get("normalized") for segment in result["segments"]]
                return "split", records if listed else records[0], details
            if not result.get("normalized"):
                return "no_record", None, details
            return "ok", [result["normalized"]] if listed else result["normalized"], details
        finally:
            if capture is not None:
                capture.from_library(manager, attempts)  # Never raises; the library still exists here.
            manager.close()


def git_revision():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10,
                              cwd=Path(__file__).resolve().parent).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def load_models(candidate, base_url):
    """Load the candidate's models (its vision model, and its reasoning model unless vision-only) in turn before its cases, each on its own role server. A model on an
    `openai` server is not loaded: that server has no load API and keeps its own model (docs/evals.md "Model servers"). A model that cannot load (out of
    memory, a broken file) is one clear load_fail per case instead of every case failing in its own words. None when all loaded."""
    try:
        for role in ROLES:
            model = candidate[role]
            url, provider = role_server(candidate, role, base_url)
            if not model or provider != "lmstudio":
                continue
            ensure_loaded(VisionConfig(base_url=url, model=model), Work.detached())
    except (ValueError, OSError) as exc:
        return f"{type(exc).__name__}: {str(exc)[:300]}"
    return None


def run(corpus, config, split="test", repeat=1, case_ids=None, network_guard=True, probe=True, echo=print, dry_run=False, keep_outputs=False,
        compare_schema=False, formats=None, capture_stages=False, vision_only=False, repo_root=None, known_good=False, donated_readings=False):
    """Run every candidate over the chosen cases, once per reading format when formats are named. Returns the run folder, or None for a dry run.

    The stages of every case are saved under the run folder (docs/evals.md "Stage capture and replay") when the corpus is the synthetic one (always) or `capture_stages`
    is set. `vision_only` (FR-30) stops each case after the handoff: no reasoning model is listed, loaded or called, and `reasoning` and `final` are `not_run`; on a
    corpus that is not synthetic it needs `capture_stages`. A capture dry run prints its stage, size and model-call lines only when `capture_stages` or `vision_only`
    is set. `repo_root` is the checkout the placement rule judges (default: this one); tests pass a folder of their own.

    `known_good` (FR-20; synthetic corpus only, refused before anything is written otherwise) runs one variant per candidate, named `<candidate>@known-good`, in place of
    the real vision candidates: no vision model is configured, and each case's reading is built from its truth file (stages.seed.KnownGood) and goes through the
    app's own extraction with the candidate's reasoning model. Such a variant is reported and never ranked.

    `donated_readings` (specs/donate-raw-replies FR-14; a corpus that is not synthetic, with `capture_stages`; refused before anything is written otherwise) does the same with
    the replies a donor's check carried: one variant per candidate, named `<candidate>@donated-reading`, no vision model named, loaded or called, each case's reading built from
    its donated replies (stages.seed.DonatedReading). A case with no donated reply is `not_scored` (`not_run: no_donated_reading`) and one whose replies the app's reader
    refuses is `not_scored` (`missing: incompatible`). Such a variant is reported and never ranked."""
    formats = check_formats(formats)  # Before the guard and any model call.
    if donated_readings:
        if corpus.synthetic:
            raise ValueError("Donated readings come from donations; the synthetic corpus has none.")
        if known_good or vision_only or formats or compare_schema:
            raise ValueError("Donated readings are a run of their own: combine them with neither --known-good, --vision-only, --formats nor --compare-schema.")
        if not capture_stages:
            raise ValueError("Donated readings are a capture option: add --capture-stages.")
    if known_good:
        if not corpus.synthetic:
            raise ValueError("Known-good inputs are built from a truth file, which only the synthetic corpus (python -m evals.synthetic) has.")
        if vision_only or formats or compare_schema:
            raise ValueError("Known-good inputs are a run of their own: combine them with neither --vision-only, --formats nor --compare-schema.")
    capture = corpus.synthetic or capture_stages  # A synthetic corpus always captures (FR-03); a donated one only when asked.
    if vision_only and not capture:
        raise ValueError("Vision-only reads are a capture option: add --capture-stages (a synthetic corpus needs nothing).")
    own_formats = {candidate["name"] for candidate in config["candidates"] if "reading_format" in candidate}  # Set in the config, not by --formats.
    config = {**config, "candidates": format_variants(config["candidates"], formats)}
    check_names(config["candidates"])  # Before the guard: an own-format candidate named like another's variant.
    if vision_only:  # Whatever the config names, no reasoning model is used.
        config = {**config, "candidates": [{**candidate, "reasoning": ""} for candidate in config["candidates"]]}
    if donated_readings:  # No vision model is named, listed, loaded or called, and no image is sent: the replies come from the donors.
        config = {**config, "candidates": [{**{key: value for key, value in candidate.items() if key != "reading_format"}, "name": candidate["name"] + DONATED_SUFFIX,
                                            "vision": ""} for candidate in config["candidates"]]}
    if known_good:  # No vision model is named, listed, loaded or called.
        # No image is read, so an own reading format goes with the vision model (docs/evals.md "Model servers").
        config = {**config, "candidates": [{**{key: value for key, value in candidate.items() if key != "reading_format"}, "name": candidate["name"] + KNOWN_GOOD_SUFFIX,
                                            "vision": ""} for candidate in config["candidates"]]}
    if compare_schema:
        config = {**config, "candidates": schema_variants(config["candidates"])}
    if capture:
        check_variants([candidate["name"] for candidate in config["candidates"]])  # Before any write.
    if network_guard:
        install_network_guard()
    if not 1 <= repeat <= 10:
        raise ValueError("Repeat each case 1 to 10 times.")
    partial = [candidate["name"] for candidate in config["candidates"] if not ((candidate["vision"] or known_good or donated_readings) and (candidate["reasoning"] or vision_only))]
    if partial:
        raise ValueError("These candidates have only a decision model, which `python -m evals.tasks --tasks decisions` measures: "
                         + ", ".join(partial) + ".")
    # Every role server and `[server] base_url`, and every model on its own server, before the first case, not with every case unread (FR-02).
    base_url = check_servers(config, config["candidates"], probe=probe, check=check_server)
    cases = corpus.cases(("admitted",), split)
    if case_ids:
        wanted = set(case_ids)
        cases = [case for case in cases if case.id in wanted]
        if len(cases) != len(wanted):
            raise ValueError("Some cases are not admitted cases of this split.")
    if not cases:
        raise ValueError(f"No admitted {split} cases to run.")
    tuned = [case.id for case in cases if case.info.split == "test" and case.info.used_for_tuning]
    if tuned:
        if capture_stages and not corpus.synthetic:  # A donated corpus: the count, never the case ids (FR-31).
            raise Refusal(f"Test cases were used to tune prompts, so they no longer measure anything: {len(tuned)} of them. "
                          "Move them to dev with `python -m evals.intake tuned`.")
        raise ValueError("Test cases were used to tune prompts, so they no longer measure anything: " + ", ".join(tuned)
                         + ". Move them to dev with `python -m evals.intake tuned`.")
    if dry_run:
        sampling = effective_sampling(config.get("sampling", {}))
        echo(f"Dry run: {len(cases)} {split} cases x {len(config['candidates'])} candidates x {repeat} repeats = "
             f"{len(cases) * len(config['candidates']) * repeat} documents. Server {base_url}; every model is listed. "
             f"Sampling: temperature {sampling['temperature']}, seed {sampling['seed']}, schema enforced {sampling['schema_enforced']}.")
        for candidate in config["candidates"]:
            echo(f"  {candidate['name']}: vision {candidate['vision'] or ('none (donated reading)' if donated_readings else 'none (known-good input)')}, reasoning {candidate['reasoning'] or 'none (vision only)'}")
        for name in formats:
            # A text page of a PDF is never sent to the vision model (pdf_reader), so only the pages of other cases count.
            pages = sum(case.info.pages for case in cases if case.info.source_kind != "native_pdf")
            mine = sum(candidate.get("reading_format") == name and not own_format(candidate, own_formats) for candidate in config["candidates"])
            echo(f"  {name}: {len(cases)} documents x {mine} candidate{'s' if mine != 1 else ''} x {repeat} repeat{'s' if repeat != 1 else ''}, "
                 f"about {pages * mine * repeat} vision calls")
        if capture_stages or vision_only:  # After every existing line (FR-28, FR-33); an unflagged dry run prints exactly the lines above.
            for line in capture_lines(corpus, config["candidates"], cases, repeat, vision_only=vision_only, donated_readings=donated_readings):
                echo(line)
        for line in server_lines(config, config["candidates"], base_url, own_formats, compare_schema=compare_schema):  # After every existing line (FR-18).
            echo(line)
        return None
    # Microseconds, so runs started in the same second still sort in order for the regression diff.
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + secrets.token_hex(3)
    folder = corpus.root / "results" / run_id
    if capture:
        check_placement(corpus, folder, repo_root)  # FR-36: refused before `results/` or the run folder is made.
    folder.mkdir(parents=True)
    capture_mode = "vision_only" if vision_only else "known_good" if known_good else "donated_reading" if donated_readings else "capture"
    manifest = {"format": RUN_FORMAT, "run_id": run_id, "started_at": utc(), "finished_at": None, "split": split, "repeat": repeat,
                "cases": len(cases), "git": git_revision(), "extraction_version": EXTRACTION_VERSION, "vision_version": VISION_VERSION,
                "base_url": base_url, "sampling": effective_sampling(config.get("sampling", {})), "formats": formats,
                "decision": config.get("decision") or decision_rules(None), "candidates": []}
    if capture:
        manifest["capture"] = {"stages": True, "mode": capture_mode}
    for candidate in config["candidates"]:
        manifest["candidates"].append({**candidate, "prompt_version": candidate_prompt_version(candidate), "roles": roles_entry(candidate, base_url),
                                       "sampling": candidate_run_sampling(candidate, config), "identity": candidate_roles_identity(candidate, base_url)})
    write_json(folder / "run.json", manifest)
    total = len(cases) * len(config["candidates"]) * repeat
    done = 0
    outputs_file = open(folder / "outputs.jsonl", "a", encoding="utf-8") if keep_outputs else None
    measures_file = open(folder / "stage-measures.jsonl", "a", encoding="utf-8") if capture else None
    captured, missing_stages = 0, {}
    known_pages = known_truth = 0  # Text-PDF pages the known-good inputs read, and those read from the truth lines.
    private = capture and not corpus.synthetic  # A donated corpus: the terminal gets counts only (FR-31).
    lmstudio, openai = lmstudio_servers({**config, "base_url": base_url}, config["candidates"]), openai_servers(config["candidates"])  # Emptied before an `openai` request.
    try:
        with open(folder / "results.jsonl", "a", encoding="utf-8") as results:
            for candidate, described in zip(config["candidates"], manifest["candidates"]):
                load_error = load_models(candidate, base_url)
                for index in range(repeat):
                    for case in cases:
                        done += 1
                        outputs = []
                        stages = CaseCapture(folder, candidate["name"], case, index, identity=described["identity"], reading_format=candidate_format(candidate),
                                             sampling=candidate_sampling_of(candidate, config),
                                             mode=capture_mode) if capture else None
                        seed = None
                        if load_error:
                            status, record, details = "load_fail", None, {"failure": "load_fail", "error": load_error}
                        else:
                            try:
                                if known_good:
                                    seed = KnownGood(case)
                                    if stages is not None:
                                        stages.reading_format = seed.format
                                elif donated_readings:
                                    seed = DonatedReading(case)
                                    if stages is not None:
                                        stages.reading_format = seed.format
                                status, record, details, outputs = run_case(case, candidate, base_url, config.get("timeout_seconds", CASE_TIMEOUT),
                                                                            candidate_sampling(candidate, config.get("sampling")), stages, vision_only, seed,
                                                                            (lmstudio, openai))
                            except GuardError:
                                raise
                            except (NoDonatedReading, SeedRefused) as exc:
                                if not donated_readings:  # A known-good seed that is refused stays an `error`, as before.
                                    status, record, details = "error", None, {"error": type(exc).__name__}
                                elif isinstance(exc, NoDonatedReading):  # A photo or scan with no donated reply: not read, not scored (G-9: a text PDF never gets here).
                                    status, record, details = "not_scored", None, {"not_scored": "no_donated_reading"}
                                    stages.unscored("not_run", "no_donated_reading")
                                else:  # Replies the app's reader will not read: another prompt, no parse, a unit it never asks for.
                                    status, record, details = "not_scored", None, {"not_scored": "incompatible"}
                                    stages.unscored("missing", "incompatible")
                            except Exception as exc:  # One broken case never stops the run; its category is reported.
                                status, record, details = "error", None, {"error": type(exc).__name__}
                        if vision_only:
                            details["vision_only"] = True
                        known_pages += details.get("known_good", {}).get("text_pages", 0)
                        known_truth += details.get("known_good", {}).get("from_truth", 0)
                        if stages is not None:
                            captured += 1
                            for _stage, (state, reason) in stages.finish(status, record).items():
                                if state == "missing":
                                    missing_stages[reason] = missing_stages.get(reason, 0) + 1
                        answers = case.answers()
                        grades = grade_case(case, answers, record, details) if status in ("ok", "split") else None
                        line = {"run_id": run_id, "candidate": candidate["name"], "reading_format": seed.format if seed else candidate_format(candidate),
                                "prompt_version": candidate_prompt_version(candidate), "run_index": index, "case_id": case.id, "donor": case.info.donor,
                                "split": case.info.split, "document_type": case.info.document_type, "source_kind": case.info.source_kind,
                                "pages": case.info.pages, "tags": list(case.info.tags), "status": status,
                                "type_correct": details.get("predicted_type") == case.info.document_type if "predicted_type" in details else None,
                                # A document that was not read or extracted is a processing failure, counted by status, never as wrong fields.
                                "grades": grades, "details": details}
                        results.write(json.dumps(line) + "\n")
                        results.flush()
                        if stages is not None:  # Counts only, from the files just written and the line above (docs/evals.md "Stage capture and replay").
                            measures_file.write(json.dumps({"run_id": run_id, "candidate": candidate["name"], "run_index": index, "case_id": case.id,
                                                            "measures": case_measures(case, folder / stages.writer.prefix, line)}) + "\n")
                            measures_file.flush()
                        if outputs_file and outputs:
                            outputs_file.write(json.dumps({"run_id": run_id, "candidate": candidate["name"], "run_index": index, "case_id": case.id,
                                                           "attempts": outputs}, ensure_ascii=False) + "\n")
                            outputs_file.flush()
                        echo(f"[{done}/{total}] {status}" if private else f"[{done}/{total}] {candidate['name']} {case.id} {status}")
    finally:
        if outputs_file:
            outputs_file.close()
        if measures_file:
            measures_file.close()
    manifest["finished_at"] = utc()
    if known_good:
        manifest["known_good"] = {"text_pages": known_pages, "from_truth": known_truth}
    write_json(folder / "run.json", manifest)
    from .report import rebuild
    rebuild(corpus, folder)
    if capture:  # After every existing line, counts only (FR-31).
        lost = sum(missing_stages.values())
        echo(f"Stages captured: {captured} variant/case/repeat folders, {lost} missing"
             + (f" ({', '.join(f'{reason}: {count}' for reason, count in sorted(missing_stages.items()))})" if lost else "") + ".")
    return folder


def marked(path):
    """Whether the corpus at `path` carries the synthetic marker; a corpus that cannot be read counts as not marked (so its errors say nothing about it)."""
    try:
        return Corpus(path).synthetic
    except Exception:  # noqa: BLE001
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--config", default=str(Path(__file__).with_name("models.toml")))
    parser.add_argument("--split", choices=("test", "dev", "all"), default="test")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--case", action="append", dest="cases")
    parser.add_argument("--dry-run", action="store_true", help="Check the server, models and cases, print what would run, and stop.")
    parser.add_argument("--keep-outputs", action="store_true", help="Also write outputs.jsonl: every model answer as text. Private.")
    parser.add_argument("--compare-schema", action="store_true", help="Also run each candidate with the JSON schema only in the prompt.")
    parser.add_argument("--capture-stages", action="store_true", help="Save every stage of every case under the run folder (private: it holds the documents' text). "
                        "A synthetic corpus always does.")
    parser.add_argument("--vision-only", action="store_true", help="Stop each case after the handoff: no reasoning model is used and a candidate may name none. "
                        "On a corpus that is not synthetic, add --capture-stages.")
    parser.add_argument("--known-good", action="store_true", help="Synthetic corpus only: read each document from its truth file instead of by a vision model, "
                        "and run the reasoning model on that reading. Reported as <candidate>@known-good, never ranked.")
    parser.add_argument("--donated-readings", action="store_true", help="A donated corpus with --capture-stages: read each document from the raw replies its donor "
                        "gave instead of by a vision model, and run the reasoning model on that reading. Reported as <candidate>@donated-reading, never ranked.")
    parser.add_argument("--formats", help="Comma-separated reading formats: each candidate runs once per format, as <candidate>@<format>. "
                        "Known: " + ", ".join(VARIANT_FORMATS) + " (spotting is set per candidate). Compared, never ranked.")
    args = parser.parse_args(argv)
    try:
        folder = run(Corpus(args.corpus), load_config(args.config, vision_only=args.vision_only), args.split, args.repeat, args.cases, dry_run=args.dry_run,
                     keep_outputs=args.keep_outputs, compare_schema=args.compare_schema, capture_stages=args.capture_stages, vision_only=args.vision_only,
                     known_good=args.known_good, donated_readings=args.donated_readings, formats=args.formats.split(",") if args.formats is not None else None)
    except (ValueError, OSError, GuardError) as exc:
        print(f"error: {private_message(exc) if args.capture_stages and not marked(args.corpus) else exc}", file=sys.stderr)
        return 1
    if folder is None:
        return 0
    corpus = Corpus(args.corpus)
    if args.capture_stages and not corpus.synthetic:  # Counts, stage names, reasons and run ids only on a donated corpus (FR-31).
        print(f"Done. Run {folder.name}; report and summary are in the corpus's results folder.")
        return 0
    print(f"Done. Report: {folder / 'report.md'}\nShareable summary (counts only): {folder / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
