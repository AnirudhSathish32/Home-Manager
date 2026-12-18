"""Reports for one run: report.md (private, for the collector) and summary.json (counts only, safe to share).

Every rate is shown with its denominator ("2 wrong of 18 checked") and a 95% Wilson interval, because a small sample
cannot show that an error is rare. Fields the donor fixed (the donor's model got them wrong) are reported apart from
fields the donor marked correct. summary.json is built from an allowlist and checked against it before it is written:
no values, names, text, paths or errors; cells with fewer than MIN_CELL cases are suppressed.
"""

from collections import Counter, defaultdict
import json
import math
import re
import statistics

from home_manager.core.answers import CRITICAL, DOCUMENT_TYPES
from home_manager.documents.extraction import EXTRACTION_VERSION
from home_manager.documents.format_parsers import FORMAT_PARSERS
from home_manager.documents.layout_context import HANDOFF_VERSION
from home_manager.documents.page_converters import PDF_CONVERTER_VERSION, SAVED_IMAGE_CONVERTER_VERSION
from home_manager.documents.pdf_reader import PDF_VERSION
from home_manager.documents.shared_page import SHARED_PAGE_VERSION
from home_manager.documents.table_engine import ENGINES_VERSION
from home_manager.models.vision import READING_FORMATS, VISION_VERSION

from .corpus import CASE_ID, TAGS, write_json
from .decision import decide
from .decision import markdown as decision_markdown
from .decision import rules as decision_rules
from .graders import BILL_GUESS_KINDS, FAILURE_KINDS, FIELD_ERRORS, GUESS_KINDS, INVESTMENT_GUESS_KINDS, RECEIPT_GUESS_KINDS, RECEIPT_ROW_COUNTS, score
from .servers import NO_SCHEMA, ROLES, tidy
from .stages import abtest
from .stages import index as stage_index
from .stages import report as stage_report
from .stages.measures import TAX_COMPONENTS
from .stages.paths import enc
from .stages.truth import KNOWN_GOOD_SUFFIX

SUMMARY_FORMAT = "home-manager-eval-summary/1"
MIN_CELL = 3
STATUSES = ("ok", "split", "no_record", "extract_failed", "not_extracted", "read_failed", "not_read", "not_captured", "timeout",
            "load_fail", "error", "replayed", "not_scored")
REPLAY_STATUSES = ("replayed", "not_scored")  # The statuses only a replay run holds: their counts are suppressed below MIN_CELL (FR-25).
SOURCE_KINDS = ("phone_photo", "scan", "screenshot", "native_pdf", "image_pdf")
PAGE_BUCKETS = ("1", "2-3", "4+")
ROW_COUNTS = ("scored", "expected", "predicted", "matched", "missing", "extra", "duplicate", "description_errors")
READERS = ("legacy", "engine")  # The old statement reader and the table engine (docs/evals.md "The two table readers").
READER_NAMES = {"legacy": "Old reader", "engine": "Table engine"}
PAY_READERS = ("engine",)  # The pay stub comparison is the engine alone (specs/pdf-table-engine-paystubs-cleanup FR-96).
READER_NAMES_PAY = {"engine": "Pay engine"}
READER_COUNTS = ("documents", "rows", "recorded", "exact", "reconcilable", "reconciled", "dropped", "unplaced", "failed")
PAY_COUNTS = ("documents", "stubs", "values", "exact", "left_out", "checkable", "checks_held", "to_review", "split_right", "unplaced", "failed")
BILL_READERS = ("engine",)  # The bill comparison is the engine alone (specs/pdf-table-engine-bills FR-124).
READER_NAMES_BILL = {"engine": "Bill engine"}
BILL_COUNTS = ("documents", "lines", "exact", "left_out", "checkable", "checks_held", "to_review", "unplaced", "failed", "files_split", "split_right",
               "split_review", "account_holder_read", "due_now", "amount_due_total")
RECEIPT_TABLE_READERS = ("engine",)  # The receipt and invoice comparison is the item engine alone (specs/pdf-table-engine-receipts FR-175).
READER_NAMES_RECEIPT = {"engine": "Item engine"}
RECEIPT_TABLE_COUNTS = ("documents", "lines", "exact", "left_out", "checkable", "checks_held", "to_review", "unplaced", "failed", "files_split", "split_right")
INVESTMENT_TABLE_READERS = ("engine",)  # The investment statement comparison is the holding engine alone (specs/pdf-table-engine-investments FR-199).
READER_NAMES_INVESTMENT = {"engine": "Holding engine"}
INVESTMENT_TABLE_COUNTS = ("documents", "holdings", "exact", "left_out", "checkable", "checks_held", "products_held", "with_issues", "unplaced", "failed", "files_split", "split_right")
GUESS_COUNTS = ("made", "right")
# docs/evals.md "Receipt items on their printed row": `whole` per receipt is summed as receipts_whole.
RECEIPT_COUNTS = ("documents", "items", "on_row", "split_rows", "amount_only", "amount_missing", "receipts_whole", "failed")
LABEL = re.compile(r"[A-Za-z0-9._:/@+-]{1,80}")
PATHLIKE = re.compile(r"^(?:[A-Za-z]:|/|\\)|\\|\.\.")


def page_bucket(pages):
    return "1" if pages <= 1 else "2-3" if pages <= 3 else "4+"


def wilson(successes, total, z=1.96):
    """95% interval for a proportion; (None, None) for an empty sample."""
    if not total:
        return None, None
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return round(max(0.0, centre - spread), 3), round(min(1.0, centre + spread), 3)


def percentile(values, share):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(share * len(ordered)) - 1))]


def case_pass(line):
    grades = line["grades"]
    if grades is None:
        return False
    fields_ok = all(field["correct"] for field in grades["fields"].values() if field["checked"])
    rows = grades["rows"]
    rows_ok = not rows["scored"] or (rows["matched"] == rows["expected"] == rows["predicted"] and rows["description_errors"] == 0)
    return line["status"] in ("ok", "split") and fields_ok and rows_ok


def aggregate(lines):
    """Everything the reports show, for one candidate's lines."""
    scored = [line for line in lines if line["status"] != "not_scored"]  # A case that was never sent (no donated reading, an incompatible reply) is counted by status alone.
    out = {"runs": len(lines), "cases": len({line["case_id"] for line in lines}), "status": Counter(line["status"] for line in lines),
           "type": Counter("correct" if line["type_correct"] else "wrong" if line["type_correct"] is False else "unknown" for line in scored),
           "fields": defaultdict(lambda: defaultdict(lambda: {"checked": 0, "wrong": 0, "errors": Counter(), "by_state": defaultdict(lambda: [0, 0])})),
           "rows": Counter(), "documents": Counter(), "strata": defaultdict(lambda: defaultdict(lambda: {"checked": 0, "wrong": 0, "cases": 0, "passed": 0})),
           "wall": [], "model_ms": [], "tokens": Counter(), "failures": Counter(), "first_try": Counter(), "arithmetic": Counter(),
           "attempts": Counter(), "readers": {reader: Counter() for reader in READERS}, "pay_readers": {reader: Counter() for reader in PAY_READERS},
           "bill_readers": {reader: Counter() for reader in BILL_READERS},
           "receipt_tables": {reader: Counter() for reader in RECEIPT_TABLE_READERS},
           "investment_tables": {reader: Counter() for reader in INVESTMENT_TABLE_READERS}, "guesses": defaultdict(Counter), "receipt_rows": Counter()}
    for line in scored:
        kind, grades = line["document_type"], line["grades"] or {"fields": {}, "rows": {"scored": False}, "document": {"fully_checked": False, "perfect": None}}
        line_checked = line_wrong = 0
        for name, field in grades["fields"].items():
            if not field["checked"]:
                continue
            cell = out["fields"][kind][name]
            cell["checked"] += 1
            cell["by_state"][field["state"]][0] += 1
            line_checked += 1
            if not field["correct"]:
                cell["wrong"] += 1
                cell["errors"][field["error"]] += 1
                cell["by_state"][field["state"]][1] += 1
                line_wrong += 1
        rows = grades["rows"]
        if rows["scored"]:
            out["rows"]["scored"] += 1
            for key in ROW_COUNTS[1:]:
                out["rows"][key] += rows[key]
        document = grades["document"]
        out["documents"]["fully_checked"] += document["fully_checked"]
        out["documents"]["perfect"] += bool(document["perfect"])
        passed = case_pass(line)
        strata = [("document_type", kind), ("source_kind", line["source_kind"]), ("pages", page_bucket(line["pages"]))]
        strata += [("tag", tag) for tag in line.get("tags") or []]
        for dimension, value in strata:
            stratum = out["strata"][dimension][value]
            stratum["checked"] += line_checked
            stratum["wrong"] += line_wrong
            stratum["cases"] += 1
            stratum["passed"] += passed
        details = line.get("details", {})
        if line["status"] in ("ok", "split") and (tax := details.get("receipt_tax")):
            totals = out.setdefault("receipt_tax", {"marks": Counter(), "coverage": Counter(),
                                                    "components": {field: Counter() for field in TAX_COMPONENTS}})
            for field in ("marks", "coverage", "lines"):
                if field in tax:
                    totals.setdefault(field, Counter()).update(tax[field])
            for field in TAX_COMPONENTS:
                totals["components"][field].update(tax["components"][field])
        if details.get("failure"):
            out["failures"][details["failure"]] += 1
        if details.get("first_try_valid") is not None:
            out["first_try"]["of"] += 1
            out["first_try"]["valid"] += details["first_try_valid"]
        if grades.get("arithmetic") is not None:
            out["arithmetic"]["of"] += 1
            out["arithmetic"]["consistent"] += grades["arithmetic"]
        for reader, grades_of in (details.get("table_readers") or {}).items():
            counts = out["readers"][reader]
            counts["documents"] += 1
            for key in ("rows", "recorded", "exact", "dropped", "failed"):
                counts[key] += grades_of[key]
            counts["unplaced"] += grades_of["unplaced"] or 0
            counts["reconcilable"] += grades_of["reconciled"] is not None
            counts["reconciled"] += bool(grades_of["reconciled"])
        for reader, counted in (details.get("pay_readers") or {}).items():
            if reader not in PAY_READERS:  # A run before the legacy pay reader was removed also recorded it; only the engine is counted.
                continue
            counts = out["pay_readers"][reader]
            counts["documents"] += 1
            for key in ("stubs", "values", "exact", "left_out", "checkable", "checks_held", "split_right", "failed"):
                counts[key] += counted[key]
            counts["unplaced"] += counted["unplaced"] or 0
            counts["to_review"] += counted.get("to_review") or 0
        for reader, counted in (details.get("bill_readers") or {}).items():
            if reader not in BILL_READERS:
                continue
            counts = out["bill_readers"][reader]
            counts["documents"] += 1
            for key in ("lines", "exact", "left_out", "checkable", "checks_held", "files_split", "split_right", "split_review", "failed"):
                counts[key] += counted[key]
            for key in ("account_holder_read", "due_now", "amount_due_total"):  # A run from before FR-149 holds none of them.
                counts[key] += counted.get(key, 0)
            counts["unplaced"] += counted["unplaced"] or 0
            counts["to_review"] += counted.get("to_review") or 0
        for reader, counted in (details.get("receipt_tables") or {}).items():
            if reader not in RECEIPT_TABLE_READERS:
                continue
            counts = out["receipt_tables"][reader]
            counts["documents"] += 1
            for key in ("lines", "exact", "left_out", "checkable", "checks_held", "files_split", "split_right", "failed"):
                counts[key] += counted[key]
            counts["unplaced"] += counted["unplaced"] or 0
            counts["to_review"] += counted.get("to_review") or 0
        for reader, counted in (details.get("investment_tables") or {}).items():
            if reader not in INVESTMENT_TABLE_READERS:
                continue
            counts = out["investment_tables"][reader]
            counts["documents"] += 1
            for key in ("holdings", "exact", "left_out", "checkable", "checks_held", "products_held", "files_split", "split_right", "failed"):
                counts[key] += counted[key]
            counts["unplaced"] += counted["unplaced"] or 0
            counts["with_issues"] += counted.get("with_issues") or 0
        if details.get("receipt_rows"):
            counted, counts = details["receipt_rows"], out["receipt_rows"]
            counts["documents"] += 1
            for key in RECEIPT_ROW_COUNTS:
                counts["receipts_whole" if key == "whole" else key] += counted[key]
            counts["failed"] += counted["failed"]
        for kind, counted in (details.get("guesses") or {}).items():
            for key in GUESS_COUNTS:
                out["guesses"][kind][key] += counted[key]
        for stage in (details.get("attempts") or {}).values():
            for key in ("calls", "follow_ups", "truncated"):
                out["attempts"][key] += stage.get(key, 0)
        if "wall_seconds" in details:
            out["wall"].append(details["wall_seconds"])
        model_ms = sum((details.get(stage) or {}).get("model_ms", 0) for stage in ("reading", "extraction"))
        if model_ms:
            out["model_ms"].append(model_ms)
        for stage in ("reading", "extraction"):
            for key in ("prompt_tokens", "completion_tokens", "model_calls"):
                out["tokens"][key] += (details.get(stage) or {}).get(key, 0)
    by_case, scores = defaultdict(list), defaultdict(list)
    for line in scored:
        by_case[line["case_id"]].append(case_pass(line))
        value = score(line["grades"])
        if value is not None:
            scores[line["case_id"]].append(value)
    # pass_all is pass^N (passed in every repeat), pass_any is pass@N (in at least one); score_spread is the mean, over
    # cases, of the standard deviation of a case's score across repeats: 0 means the model gives the same answers each time.
    spreads = [statistics.pstdev(values) for values in scores.values() if len(values) > 1]
    out["consistency"] = {"cases": len(by_case), "pass_all": sum(all(runs) for runs in by_case.values()),
                          "pass_any": sum(any(runs) for runs in by_case.values()), "repeats": max((len(runs) for runs in by_case.values()), default=0),
                          "score_spread": round(statistics.fmean(spreads), 4) if spreads else None}
    out["mean_score"] = round(statistics.fmean(value for values in scores.values() for value in values), 4) if scores else None
    out["passed_cases"] = {case for case, runs in by_case.items() if runs and runs[0]}
    out["failed_cases"] = {case for case, runs in by_case.items() if runs and not runs[0]}
    return out


REASONING_STAGES = ("reasoning", "final")  # What a reasoning replay recomputes (evals/replay.py).
NOT_COMPARED_MODES = ("vision_only", "known_good", "donated_reading")  # A capture that stops after the handoff, or reads known-good input or donated readings, is never diffed against a normal run (G-7).


def mode_of(manifest):
    return (manifest.get("capture") or {}).get("mode")


def vision_only_run(manifest):
    return mode_of(manifest) == "vision_only"


def stage_run(manifest):
    """True for a replay (docs/evals.md "Stage capture and replay"): it is compared with its baseline by the one-stage A/B, never ranked, and has no regression diff."""
    return bool(manifest.get("replay_of"))


def previous_run(corpus, folder, manifest):
    """The latest finished run before this one over the same split, for the regression diff. A replay, a vision-only capture and a known-good capture are skipped,
    and have no previous run of their own: no run is diffed against a replay, an all-`not_extracted` run or a known-good run."""
    earlier = []
    if mode_of(manifest) in NOT_COMPARED_MODES or stage_run(manifest):
        return None
    for path in corpus.results():
        if path.name >= folder.name or not (path / "results.jsonl").exists():
            continue
        other = json.loads((path / "run.json").read_text(encoding="utf-8"))
        if mode_of(other) in NOT_COMPARED_MODES or stage_run(other):
            continue
        if other.get("finished_at") and other.get("split") == manifest["split"]:
            earlier.append(path)
    return earlier[-1] if earlier else None


def read_lines(folder):
    path = folder / "results.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def ratio(wrong, total, suppress=True):
    if suppress and total < MIN_CELL:
        return {"suppressed": True}
    low, high = wilson(total - wrong, total)
    return {"wrong": wrong, "of": total, "accuracy_low": low, "accuracy_high": high}


def share(part, whole):
    return round(part / whole, 4) if whole else None


def reader_summary(stats):
    """The text-PDF statements each reader read (docs/evals.md "The two table readers"), counts and shares only. Suppressed below MIN_CELL
    statements, like any other cell. The old reader names no unplaced lines, so its count is null."""
    counts = stats["readers"]
    documents = counts["engine"]["documents"]
    if not documents:
        return None
    if documents < MIN_CELL:
        return {"suppressed": True}
    return {reader: {**{key: counts[reader][key] for key in READER_COUNTS if key != "unplaced" or reader == "engine"},
                     **({"unplaced": None} if reader == "legacy" else {}),
                     "exact_share": share(counts[reader]["exact"], counts[reader]["rows"]),
                     "reconciled_share": share(counts[reader]["reconciled"], counts[reader]["reconcilable"])} for reader in READERS}


def pay_reader_summary(stats):
    """The text-PDF pay stubs the pay engine read (docs/evals.md "The two table readers"), counts and shares only. Suppressed below MIN_CELL pay stub
    files, like any other cell."""
    counts = stats["pay_readers"]
    documents = counts["engine"]["documents"]
    if not documents:
        return None
    if documents < MIN_CELL:
        return {"suppressed": True}
    return {reader: {**{key: counts[reader][key] for key in PAY_COUNTS},
                     "exact_share": share(counts[reader]["exact"], counts[reader]["values"]),
                     "checks_share": share(counts[reader]["checks_held"], counts[reader]["checkable"])} for reader in PAY_READERS}


def bill_reader_summary(stats):
    """The text-PDF bills the bill engine read (docs/evals.md "The two table readers"), counts and shares only. Suppressed below MIN_CELL bill files, like
    any other cell."""
    counts = stats["bill_readers"]
    documents = counts["engine"]["documents"]
    if not documents:
        return None
    if documents < MIN_CELL:
        return {"suppressed": True}
    return {reader: {**{key: counts[reader][key] for key in BILL_COUNTS},
                     "exact_share": share(counts[reader]["exact"], counts[reader]["lines"]),
                     "checks_share": share(counts[reader]["checks_held"], counts[reader]["checkable"])} for reader in BILL_READERS}


def receipt_table_summary(stats):
    """The text-PDF receipts and invoices the item engine read (docs/evals.md "The two table readers"), counts and shares only. Suppressed below MIN_CELL files, like
    any other cell."""
    counts = stats["receipt_tables"]
    documents = counts["engine"]["documents"]
    if not documents:
        return None
    if documents < MIN_CELL:
        return {"suppressed": True}
    return {reader: {**{key: counts[reader][key] for key in RECEIPT_TABLE_COUNTS},
                     "exact_share": share(counts[reader]["exact"], counts[reader]["lines"]),
                     "checks_share": share(counts[reader]["checks_held"], counts[reader]["checkable"])} for reader in RECEIPT_TABLE_READERS}


def investment_table_summary(stats):
    """The text-PDF investment statements the holding engine read (docs/evals.md "The two table readers"), counts and shares only. Suppressed below MIN_CELL files, like
    any other cell."""
    counts = stats["investment_tables"]
    documents = counts["engine"]["documents"]
    if not documents:
        return None
    if documents < MIN_CELL:
        return {"suppressed": True}
    return {reader: {**{key: counts[reader][key] for key in INVESTMENT_TABLE_COUNTS},
                     "exact_share": share(counts[reader]["exact"], counts[reader]["holdings"]),
                     "checks_share": share(counts[reader]["checks_held"], counts[reader]["checkable"])} for reader in INVESTMENT_TABLE_READERS}


def receipt_row_summary(stats):
    """docs/evals.md "Receipt items on their printed row": counts and a share only. Suppressed below MIN_CELL receipts, like any other cell."""
    counts = stats["receipt_rows"]
    if not counts["documents"]:
        return None
    if counts["documents"] < MIN_CELL:
        return {"suppressed": True}
    return {**{key: counts[key] for key in RECEIPT_COUNTS}, "on_row_share": share(counts["on_row"], counts["items"])}


def guess_kinds(stats):
    """The guess kinds a run reports: the pay engine's always, the bill engine's besides when the run read text-PDF bills and the item engine's when it read
    text-PDF receipts or invoices."""
    kinds = GUESS_KINDS
    if stats["bill_readers"]["engine"]["documents"]:
        kinds += tuple(kind for kind in BILL_GUESS_KINDS if kind not in kinds)
    if stats["receipt_tables"]["engine"]["documents"]:
        kinds += tuple(kind for kind in RECEIPT_GUESS_KINDS if kind not in kinds)
    if stats["investment_tables"]["engine"]["documents"]:
        kinds += tuple(kind for kind in INVESTMENT_GUESS_KINDS if kind not in kinds)
    return kinds


def guess_summary(stats):
    """How many guesses the pay, bill, item and holding engines made of each kind, and how many were right (the values they chose equal the answers; FR-74, FR-124, FR-175).
    Suppressed with the pay stub, bill and receipt comparisons when they are, since all rest on the same few files."""
    documents = (stats["pay_readers"]["engine"]["documents"] + stats["bill_readers"]["engine"]["documents"] + stats["receipt_tables"]["engine"]["documents"]
                 + stats["investment_tables"]["engine"]["documents"])
    if not documents and not stats["guesses"]:
        return None
    if documents < MIN_CELL:
        return {"suppressed": True}
    return {kind: {key: stats["guesses"][kind][key] for key in GUESS_COUNTS} for kind in guess_kinds(stats)}


def stage_counts(folder, lines, only=None):
    """Per candidate, `{stage: {"ran": n, "not_run": Counter(reason), "missing": Counter(reason)}}` over a capture run's result lines (docs/evals.md "Stage capture and replay").

    Each line's `stages.json` is read only through `stage_index.statuses` (stage statuses and reasons: never units, sampling, identity or transforms, FR-35). A line
    with no index counts every stage `missing: index_write_failed` (FR-05: the case's folder was removed because its index could not be written)."""
    out = {}
    for line in lines:
        found = None
        case_id, run_index = line.get("case_id"), line.get("run_index")
        if isinstance(case_id, str) and CASE_ID.fullmatch(case_id) and isinstance(run_index, int) and not isinstance(run_index, bool) and run_index >= 0:
            try:
                found = stage_index.statuses(folder / "stages" / enc(line["candidate"]) / case_id / str(run_index) / "stages.json")
            except (OSError, ValueError):
                found = None
        counts = out.setdefault(line["candidate"], {stage: {"ran": 0, "not_run": Counter(), "missing": Counter()} for stage in only or stage_index.STAGES})
        for stage in counts:
            status, reason = (found[stage]["status"], found[stage]["reason"]) if found else ("missing", "index_write_failed")
            if status == "ran":
                counts[stage]["ran"] += 1
            else:
                counts[stage][status][reason] += 1
    return out


def count_cell(count):
    """A count cell of the summary: the count, or `{"suppressed": true}` below MIN_CELL (FR-25)."""
    return count if count >= MIN_CELL else {"suppressed": True}


def stage_summary(counts):
    """The summary's `stages`: `{stage: {"ran": c, "not_run": {reason: c}, "missing": {reason: c}}}`; a zero is left out."""
    out = {}
    for stage in counts:
        entry = {}
        if counts[stage]["ran"]:
            entry["ran"] = count_cell(counts[stage]["ran"])
        for status in ("not_run", "missing"):
            if counts[stage][status]:
                entry[status] = {reason: count_cell(count) for reason, count in sorted(counts[stage][status].items())}
        out[stage] = stage_report.whole_group(entry)  # One stage's cells are one group (FR-25).
    return out


def stage_table(counts):
    """The report's stage-capture block for one candidate (private: exact counts)."""
    def cells(found):
        return ", ".join(f"{reason} {count}" for reason, count in sorted(found.items())) or "—"
    out = ["", "**Stage capture** (docs/evals.md \"Stage capture and replay\"): what each stage of the reading pipeline produced, per document read.", "",
           "| Stage | Ran | Not run (reason) | Missing (reason) |", "|---|---|---|---|"]
    for stage in counts:
        out.append(f"| {stage} | {counts[stage]['ran']} | {cells(counts[stage]['not_run'])} | {cells(counts[stage]['missing'])} |")
    return out


# The version strings a summary may carry for a stage: the code's own constants and the reading formats' versions. Anything else is "unlabelled".
STAGE_VERSION_LABELS = frozenset({PDF_VERSION, PDF_CONVERTER_VERSION, SAVED_IMAGE_CONVERTER_VERSION, str(SHARED_PAGE_VERSION), ENGINES_VERSION, HANDOFF_VERSION,
                                  EXTRACTION_VERSION, VISION_VERSION, *READING_FORMATS.values(), *(parser.VERSION for parser in FORMAT_PARSERS.values())})
UNLABELLED = "unlabelled"


def version_label(value):
    return value if isinstance(value, str) and value in STAGE_VERSION_LABELS else UNLABELLED


def versions_ok(value):
    """A stage's version in a summary: one label, or a sorted list of two or more distinct labels (a replay over several kinds of case)."""
    labels = STAGE_VERSION_LABELS | {UNLABELLED}
    return value in labels if isinstance(value, str) else (isinstance(value, list) and len(value) > 1 and value == sorted(set(value)) and all(item in labels for item in value))


def plain_label(value):
    """A string read from `run.json` for the summary (a model id, a quantization, a git revision, a run id), written only when it is a plain label (`LABEL`, not
    `PATHLIKE`; FR-35); any other string becomes `unlabelled`. None and numbers pass: `check_summary` judges them."""
    if isinstance(value, str) and not (LABEL.fullmatch(value) and not PATHLIKE.search(value)):
        return UNLABELLED
    return value


def candidate_keys(manifest):
    """{candidate name: the key it has in the summary}: the name when it is a plain label, else `unlabelled` (numbered when several are not), so a name read from a
    `run.json` that was edited by hand never reaches the file as text."""
    keys, plain = {}, 0
    for candidate in manifest["candidates"]:
        name = candidate["name"]
        if plain_label(name) == name:
            keys[name] = name
        else:
            plain += 1
            keys[name] = UNLABELLED if plain == 1 else f"{UNLABELLED}-{plain}"
    return keys


def summary(manifest, results, regressions, stages=None, measures=None, ab=None, unscored=None):
    """The shareable summary: built only from allowlisted keys, enums and counts. `stages`: stage_counts of a capture run; `measures`: its stage-measures lines (the scorecard counts).
    `ab`: the A/B rows of a replay and `unscored`: its cases that were not scored, by reason (both counts only)."""
    scorecard = stage_report.scorecard_summary(measures, count_cell) if measures else {}
    candidates, keys = {}, candidate_keys(manifest)
    for candidate in manifest["candidates"]:
        name = candidate["name"]
        stats = results.get(name)
        if stats is None:
            continue
        key = keys[name]
        fields = {}
        for kind in DOCUMENT_TYPES:
            for field in CRITICAL[kind]:
                cell = stats["fields"].get(kind, {}).get(field)
                if not cell or not cell["checked"]:
                    continue
                entry = ratio(cell["wrong"], cell["checked"])
                if not entry.get("suppressed"):
                    entry["errors"] = {error: cell["errors"][error] for error in FIELD_ERRORS if cell["errors"][error]}
                    entry["donor_marked"] = {state: ratio(counts[1], counts[0]) for state, counts in sorted(cell["by_state"].items())}
                fields.setdefault(kind, {})[field] = entry
        strata = {}
        for dimension, allowed in (("document_type", DOCUMENT_TYPES), ("source_kind", SOURCE_KINDS), ("pages", PAGE_BUCKETS), ("tag", TAGS)):
            for value in allowed:
                stratum = stats["strata"].get(dimension, {}).get(value)
                if stratum and stratum["cases"]:
                    strata.setdefault(dimension, {})[value] = ({"suppressed": True} if stratum["cases"] < MIN_CELL else
                                                               {"cases": stratum["cases"], "passed": stratum["passed"], "fields": ratio(stratum["wrong"], stratum["checked"])})
        identity = candidate.get("identity", {})
        candidates[key] = {
            "vision": plain_label(candidate["vision"] or None), "reasoning": plain_label(candidate["reasoning"] or None),  # None: a vision-only candidate names no reasoning model; a known-good one no vision model.
            "quantization": {role: plain_label(identity.get(role, {}).get("quantization", "unknown")) for role in ("vision", "reasoning")},
            "runs": stats["runs"], "cases": stats["cases"],
            # In a replay run every status cell is a count cell (FR-25); a capture or plain run keeps today's exact counts.
            "status": {status: count_cell(stats["status"][status]) if ab is not None or status in REPLAY_STATUSES else stats["status"][status]
                       for status in STATUSES if stats["status"][status]},
            "type": dict(stats["type"]), "fields": fields,
            "rows": {key: stats["rows"][key] for key in ROW_COUNTS},
            "documents": {"fully_checked": stats["documents"]["fully_checked"], "perfect": stats["documents"]["perfect"]},
            "strata": strata, "consistency": stats["consistency"], "mean_score": stats["mean_score"],
            "failures": {kind: stats["failures"][kind] for kind in FAILURE_KINDS if stats["failures"][kind]},
            "first_try": {"valid": stats["first_try"]["valid"], "of": stats["first_try"]["of"]},
            "arithmetic": {"consistent": stats["arithmetic"]["consistent"], "of": stats["arithmetic"]["of"]},
            "attempts": {key: stats["attempts"][key] for key in ("calls", "follow_ups", "truncated")},
            "timing": {"wall_seconds_p50": percentile(stats["wall"], .5), "wall_seconds_p95": percentile(stats["wall"], .95),
                       "model_seconds_p50": round(percentile(stats["model_ms"], .5) / 1000, 1) if stats["model_ms"] else None,
                       "model_seconds_p95": round(percentile(stats["model_ms"], .95) / 1000, 1) if stats["model_ms"] else None,
                       **{key: stats["tokens"][key] for key in ("model_calls", "prompt_tokens", "completion_tokens")}},
            "regressions": regressions.get(name, {"newly_failing": [], "newly_passing": []}),
        }
        if "receipt_tax" in stats:
            candidates[key]["receipt_tax"] = tax_summary(stats["receipt_tax"])
        if candidate.get("reading_format"):  # Copied only as one of the known format names.
            if not (isinstance(candidate["reading_format"], str) and candidate["reading_format"] in READING_FORMATS):
                raise ValueError("A candidate's reading_format is not a known reading format.")
            candidates[key]["reading_format"] = candidate["reading_format"]
        if stages and name in stages:
            candidates[key]["stages"] = stage_summary(stages[name])
        if name in scorecard:
            candidates[key]["scorecard"] = scorecard[name]
        if ab is not None:
            candidates[key]["ab"] = stage_report.ab_summary([row for row in ab if row["candidate"] == name], count_cell)
            candidates[key]["replay"] = stage_report.replay_summary((unscored or {}).get(name), count_cell)
            if stage_report.holds_suppressed(candidates[key]["status"]) or stage_report.holds_suppressed(candidates[key]["replay"]):
                candidates[key]["status"] = candidates[key]["replay"] = {"suppressed": True}  # `replay` breaks down `not_scored`: the two are one group (FR-25, E3).
        if reader_summary(stats):
            candidates[key]["table_readers"] = reader_summary(stats)
        if pay_reader_summary(stats):
            candidates[key]["pay_readers"] = pay_reader_summary(stats)
        if bill_reader_summary(stats):
            candidates[key]["bill_readers"] = bill_reader_summary(stats)
        if receipt_table_summary(stats):
            candidates[key]["receipt_tables"] = receipt_table_summary(stats)
        if investment_table_summary(stats):
            candidates[key]["investment_tables"] = investment_table_summary(stats)
        if guess_summary(stats) is not None:
            candidates[key]["guesses"] = guess_summary(stats)
        if receipt_row_summary(stats):
            candidates[key]["receipt_rows"] = receipt_row_summary(stats)
    data = {"format": SUMMARY_FORMAT, "run_id": plain_label(manifest["run_id"]), "split": manifest["split"], "repeat": manifest["repeat"],
            "git": plain_label(manifest["git"]), "extraction_version": plain_label(manifest["extraction_version"]), "vision_version": plain_label(manifest["vision_version"]),
            "started_at": plain_label(manifest["started_at"]), "finished_at": plain_label(manifest["finished_at"]), "candidates": candidates}
    if "sampling" in manifest:
        data["sampling"] = {key: manifest["sampling"][key] for key in ("temperature", "seed", "schema_enforced")}
    if stage_run(manifest):
        data["replay_of"], data["replay_stage"] = plain_label(manifest["replay_of"]), manifest["stage"]
        data["stage_versions"] = {stage: stage_index.version_value(dict.fromkeys(version_label(item) for item in stage_index.version_list(version) or [UNLABELLED]))
                                  for stage, version in (manifest.get("stage_versions") or {}).items() if stage in stage_index.STAGES}
    check_summary(data)
    return data


# The only strings summary.json may hold, by key. Everything else is a number, a boolean, null or an enum key.
LABEL_KEYS = {"run_id", "git", "extraction_version", "vision_version", "started_at", "finished_at", "vision", "reasoning", "replay_of"}
ENUM_VALUES = {"format": {SUMMARY_FORMAT}, "split": {"dev", "test", "all"}, "reading_format": set(READING_FORMATS),
               "replay_stage": {"parser", "pdf", "shared_page", "engine", "handoff", "reasoning"}}
CASE_LISTS = {"newly_failing", "newly_passing"}


def allowed_keys():
    keys = {"format", "run_id", "split", "repeat", "git", "extraction_version", "vision_version", "started_at", "finished_at", "candidates",
            "vision", "reasoning", "quantization", "runs", "cases", "status", "type", "fields", "rows", "documents", "strata", "consistency",
            "timing", "regressions", "suppressed", "wrong", "of", "accuracy_low", "accuracy_high", "errors", "donor_marked", "passed",
            "fully_checked", "perfect", "pass_all", "pass_any", "repeats", "correct", "unknown", "fixed", "document_type", "source_kind", "pages",
            "wall_seconds_p50", "wall_seconds_p95", "model_seconds_p50", "model_seconds_p95", "model_calls", "prompt_tokens", "completion_tokens",
            "sampling", "temperature", "seed", "schema_enforced", "mean_score", "score_spread", "failures", "first_try", "valid", "arithmetic",
            "consistent", "attempts", "calls", "follow_ups", "truncated", "tag", "table_readers", "legacy", "engine", "recorded", "exact",
            "reconcilable", "reconciled", "dropped", "unplaced", "failed", "exact_share", "reconciled_share", "pay_readers", "stubs", "values",
            "left_out", "checkable", "checks_held", "to_review", "split_right", "checks_share", "guesses", "made", "right", "bill_readers", "lines", "files_split",
            "split_review", "account_holder_read", "due_now", "amount_due_total", "reading_format", "stages", "ran", "not_run", "missing",
            "replay_of", "replay_stage", "stage_versions", "replay", "ab", "better", "worse", "same", "not_comparable", "incompatible"}
    keys |= stage_report.scorecard_keys()
    keys |= set(stage_index.STAGES) | set(stage_index.NOT_RUN_REASONS) | set(stage_index.DONATED_NOT_RUN_REASONS) | set(stage_index.MISSING_REASONS)
    keys |= {"receipt_rows", "on_row_share", "receipt_tables", "investment_tables", "holdings", "products_held", "with_issues"} | set(RECEIPT_COUNTS)
    keys |= set(STATUSES) | set(SOURCE_KINDS) | set(PAGE_BUCKETS) | set(ROW_COUNTS) | set(DOCUMENT_TYPES) | set(FIELD_ERRORS) | CASE_LISTS
    keys |= set(FAILURE_KINDS) | set(TAGS) | set(GUESS_KINDS) | set(BILL_GUESS_KINDS) | set(RECEIPT_GUESS_KINDS) | set(INVESTMENT_GUESS_KINDS)
    keys |= {field for fields in CRITICAL.values() for field in fields}
    return keys


def tax_summary(tax):
    def group(counts):
        return stage_report.whole_group({key: count_cell(value) for key, value in counts.items()})

    return {**{key: group(tax[key]) for key in ("marks", "coverage", "lines") if key in tax},
            "components": {key: group(tax["components"][key]) for key in TAX_COMPONENTS}}


def check_tax_summary(tax):
    def require(condition):
        if not condition:
            raise ValueError("Invalid receipt_tax summary group.")

    def check(group, keys):
        require(isinstance(group, dict))
        if set(group) == {"suppressed"} and group["suppressed"] is True:
            return False
        require(set(group) == set(keys) and all(type(n) is int and n >= MIN_CELL for n in group.values()))
        return True

    required = {"marks", "components", "coverage"}
    require(isinstance(tax, dict) and set(tax) in (required, required | {"lines"}))
    components = tax["components"]
    require(isinstance(components, dict) and set(components) == set(TAX_COMPONENTS))
    for pair in (tax["marks"], *components.values()):
        if check(pair, ("right", "checked")):
            require(pair["right"] <= pair["checked"])
    coverage = tax["coverage"]
    if check(coverage, ("checked", "predicted", "missing", "right")):
        require(coverage["right"] <= coverage["predicted"] and coverage["predicted"] + coverage["missing"] == coverage["checked"])
    if "lines" in tax:
        lines = tax["lines"]
        if check(lines, ("expected", "predicted", "missing", "extra")):
            require(lines["expected"] - lines["missing"] == lines["predicted"] - lines["extra"] >= 0)


def check_summary(data):
    """Refuse a summary holding anything outside the allowlist: the last line of defence for the shareable file."""
    keys = allowed_keys()

    def safe_label(value):
        return isinstance(value, str) and LABEL.fullmatch(value) is not None and not PATHLIKE.search(value)

    def walk(value, key=None, path="summary", *, candidate=False):
        if key == "stage_versions" and path.count(".") == 1:  # Stage names to version labels, before the generic rules (its keys are also summary keys with other meanings).
            if not isinstance(value, dict) or any(name not in stage_index.STAGES or not versions_ok(item) for name, item in value.items()):
                raise ValueError(f"{path}: unexpected value.")
            return
        # An enum key holds one allowed string, checked before any recursion (`split` is also a status count, deeper down).
        if key in ENUM_VALUES and (key == "reading_format" or path.count(".") == 1) and not (isinstance(value, str) and value in ENUM_VALUES[key]):
            raise ValueError(f"{path}: unexpected value.")
        if isinstance(value, dict):
            for name, item in value.items():
                if key == "candidates":
                    if not safe_label(name):
                        raise ValueError(f"{path}: a candidate name is not a plain label.")
                elif name == "receipt_tax" and candidate:
                    check_tax_summary(item)
                    continue
                elif name not in keys:
                    raise ValueError(f"{path}: key {name!r} is not allowed in a summary.")
                walk(item, name if key != "candidates" else "candidate", f"{path}.{name}", candidate=path == "summary.candidates")
        elif isinstance(value, list):
            if key not in CASE_LISTS:
                raise ValueError(f"{path}: lists are not allowed here.")
            for item in value:
                if not (isinstance(item, str) and CASE_ID.fullmatch(item)):
                    raise ValueError(f"{path}: only case IDs may be listed.")
        elif isinstance(value, str):
            if key in ENUM_VALUES:
                if value not in ENUM_VALUES[key]:
                    raise ValueError(f"{path}: unexpected value.")
            elif key in LABEL_KEYS or path.split(".")[-2:-1] == ["quantization"]:
                if not safe_label(value):
                    raise ValueError(f"{path}: not a plain label.")
            else:
                raise ValueError(f"{path}: text is not allowed here.")
        elif not (value is None or isinstance(value, (bool, int, float))):
            raise ValueError(f"{path}: unexpected value type.")

    walk(data)
    new_groups(data)
    return data


def new_groups(data):
    """FR-25, complementary suppression: each group of the new summary counts is shown whole or is `{"suppressed": true}` whole; a shown group holding a suppressed
    cell would let the suppressed count be derived from the cells beside it."""
    def check(group, path):
        if group != {"suppressed": True} and stage_report.holds_suppressed(group):
            raise ValueError(f"{path}: a group with a suppressed cell must be suppressed whole.")

    replay_run = "replay_of" in data or "replay_stage" in data  # A replay run is known from the summary's own metadata, not from what a candidate holds.
    for key, candidate in data["candidates"].items():
        path = f"summary.candidates.{key}"
        for stage, entry in candidate.get("stages", {}).items():
            check(entry, f"{path}.stages.{stage}")
        for stage, found in candidate.get("ab", {}).items():
            for measure, entry in found.items():
                check(entry, f"{path}.ab.{stage}.{measure}")
        for stage, found in candidate.get("scorecard", {}).items():
            if stage == "shadow" or found == {"suppressed": True}:
                check(found, f"{path}.scorecard.{stage}")
                continue
            for name, entry in found.items():  # Reader measures sit one level deeper, under their group (photo, text_pdf).
                if name in ("photo", "text_pdf"):
                    for measure, item in entry.items():
                        check(item, f"{path}.scorecard.{stage}.{name}.{measure}")
                else:
                    check(entry, f"{path}.scorecard.{stage}.{name}")
        if replay_run or "replay" in candidate:  # A replay run: the status and the replay breaking it down are one group.
            if replay_run and "replay" not in candidate:
                raise ValueError(f"{path}: a replay run's candidate holds its replay counts.")
            if any(stage_report.holds_suppressed(candidate.get(name)) for name in ("status", "replay")):
                for name in ("status", "replay"):
                    if candidate.get(name) != {"suppressed": True}:
                        raise ValueError(f"{path}.{name}: a replay run's status and replay are suppressed together.")


def regression_diff(lines, previous_lines):
    """Per candidate: case IDs that failed now but passed in the previous run, and the reverse (first repeat only)."""
    def outcome(rows):
        return {(line["candidate"], line["case_id"]): case_pass(line) for line in rows if line["run_index"] == 0}
    now, before = outcome(lines), outcome(previous_lines)
    diff = defaultdict(lambda: {"newly_failing": [], "newly_passing": []})
    for key in sorted(now.keys() & before.keys()):
        if before[key] and not now[key]:
            diff[key[0]]["newly_failing"].append(key[1])
        elif now[key] and not before[key]:
            diff[key[0]]["newly_passing"].append(key[1])
    return dict(diff)


def rebuild(corpus, folder):
    """(Re)write report.md and summary.json from run.json and results.jsonl."""
    manifest = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    lines = read_lines(folder)
    previous = previous_run(corpus, folder, manifest)
    regressions = regression_diff(lines, read_lines(previous)) if previous else {}
    results = {candidate["name"]: aggregate([line for line in lines if line["candidate"] == candidate["name"]])
               for candidate in manifest["candidates"] if any(line["candidate"] == candidate["name"] for line in lines)}
    replayed = stage_run(manifest)
    recomputed = (REASONING_STAGES if manifest["stage"] == "reasoning" else abtest.RECOMPUTED[manifest["stage"]]) if replayed else None
    stages = stage_counts(folder, lines, only=recomputed) if (manifest.get("capture") or {}).get("stages") else None
    measures = stage_report.read_measures(folder) if stages is not None else None
    ab = unscored = None
    if replayed:
        try:  # A reasoning replay sets models side by side on one saved handoff, never one run's code against another's: it has no one-stage A/B.
            ab = [] if manifest["stage"] == "reasoning" else abtest.compare(corpus, folder, manifest, lines)
        except (OSError, ValueError, KeyError):  # A baseline that is gone leaves nothing to compare with.
            ab = []
        unscored = abtest.unscored_counts(folder, lines)
    write_json(folder / "summary.json", summary(manifest, results, regressions, stages, measures, ab, unscored))
    notes = server_notes(manifest, json.loads((previous / "run.json").read_text(encoding="utf-8"))) if previous else None
    (folder / "report.md").write_text(markdown(manifest, results, regressions, previous.name if previous else None, stages, measures, ab, unscored, notes), encoding="utf-8")


def schema_comparison(pairs):
    """docs/evals.md: each candidate with the schema enforced by the server and with it only in the prompt.
    pairs: [(name, enforced, prompt_only)], each {runs, valid, failures: Counter, first_try: (valid, of), score}."""
    if not pairs:
        return []
    out = ["## Schema enforcement", "", "Each candidate ran twice: with the JSON schema enforced by the server (as the app runs), and with the "
           "schema only in the prompt. Only the enforced runs count in the decision.", "",
           "| Candidate | Schema | Valid answers | Not JSON | Wrong shape | Cut off | First answers valid | Mean score |", "|---|---|---|---|---|---|---|---|"]
    for name, enforced, prompt in pairs:
        for label, value in (("enforced", enforced), ("prompt only", prompt)):
            if value is None:
                continue
            out.append(f"| {name} | {label} | {value['valid']} of {value['runs']} | {value['failures']['parse_fail']} | {value['failures']['schema_fail']} | "
                       f"{value['failures']['truncated']} | {value['first_try'][0]} of {value['first_try'][1]} | {value['score']:.1%} |")
    return out + [""]


def schema_pairs(manifest, summaries):
    """[(name, enforced, prompt_only)] for every candidate that ran with a @no-schema variant."""
    names = [candidate["name"] for candidate in manifest["candidates"]]
    return [(name, summaries.get(name), summaries.get(name + NO_SCHEMA)) for name in names
            if not name.endswith(NO_SCHEMA) and name + NO_SCHEMA in names]


def known_good_name(name):
    """A known-good variant (`<candidate>@known-good`, docs/evals.md "Stage capture and replay"): its reading is built from the truth, so it measures the stages after
    the reader and is never ranked."""
    return name.endswith(KNOWN_GOOD_SUFFIX)


DONATED_SUFFIX = "@donated-reading"  # A donated-reading variant (`<candidate>@donated-reading`, specs/donate-raw-replies FR-14): its reading is a donor's, so it is never ranked.


def donated_name(name):
    return name.endswith(DONATED_SUFFIX)


def unranked_name(name):
    """A variant whose reading no model of the run made (known-good or donated): measured and reported, never ranked."""
    return known_good_name(name) or donated_name(name)


def known_good_run(manifest):
    """True when every candidate of the run is a known-good or donated-reading variant: the run names no model winner (its table is not a leaderboard)."""
    candidates = manifest["candidates"]
    return bool(candidates) and all(unranked_name(candidate["name"]) for candidate in candidates)


def donated_run(manifest):
    return mode_of(manifest) == "donated_reading"


def donated_decision():
    return ["## Decision", "", "Donated readings (not ranked): no vision model; each case read from its donor's saved replies.", ""]


def known_good_decision(manifest):
    found = manifest.get("known_good") or {}
    out = ["## Decision", "", "**Known-good input (not ranked): no model is ranked.**", "",
           "Each document was read from its truth file instead of by a vision model (no vision model was called), and every later stage ran on that reading with the "
           "candidate's reasoning model. The variants measure the stages after the reader, are shown apart, and never enter the decision rule.", ""]
    if "text_pages" in found:
        out += [f"Text-PDF pages read from truth: {found['from_truth']} of {found['text_pages']}. The other text-PDF pages were read from the PDF's own text layer, which "
                "already equals the printed lines.", ""]
    return out


def decision_rows(manifest, results):
    """One decision row per candidate for evals.decision: the documents suite counts as a single task. Schema variants
    (A15), `--formats` variants, candidates reading in a format other than v7-lines and known-good variants are measurements only: the app always enforces the schema and
    reads with one format, and a known-good reading is not one a model made, so they are never ranked (docs/evals.md "Reading formats"). A candidate that sets
    `reading_format = "v7-lines"` itself is ranked."""
    rows = []
    for candidate in manifest["candidates"]:
        stats = results.get(candidate["name"])
        if stats is None or candidate.get("schema_enforced") is False or not format_ranked(candidate, manifest) or unranked_name(candidate["name"]):
            continue
        consistency = stats["consistency"]
        share = (consistency["pass_all"] if consistency["repeats"] > 1 else len(stats["passed_cases"])) / consistency["cases"] if consistency["cases"] else 0.0
        money = sum(cell["wrong"] for kind in stats["fields"].values() for name, cell in kind.items() if name.endswith("_minor"))
        rows.append({"name": candidate["name"], "runs": stats["runs"], "valid": stats["status"]["ok"] + stats["status"]["split"],
                     "money_errors": money, "pass_all": {"documents": share}, "scores": {"documents": stats["mean_score"] or 0.0},
                     "p95": percentile(stats["wall"], .95), "judge": None})
    return rows


def format_ranked(candidate, manifest):
    """True when the candidate's reading format does not keep it out of the ranking (specs/eval-model-servers FR-11): it has none, or reads in `v7-lines` by its own
    config and is not a `--formats` variant. A variant is named `<candidate>@<format>` (less a `@no-schema` suffix) in a run that was given `--formats`."""
    fmt = candidate.get("reading_format")
    if not fmt:
        return True
    variant = bool(manifest.get("formats")) and candidate["name"].removesuffix(NO_SCHEMA).endswith("@" + fmt)
    return fmt == "v7-lines" and not variant


def format_unranked(candidate, manifest):
    """True for a candidate that is measured and compared but kept out of the ranking by its reading format alone (a schema variant is unranked for its own reason)."""
    return bool(candidate.get("reading_format")) and not format_ranked(candidate, manifest) and candidate.get("schema_enforced") is not False


def format_run(manifest):
    """True when every candidate of the run reads in a format that keeps it unranked (a `--formats` variant, or a format of its own other than v7-lines): a format
    comparison names no model winner (docs/evals.md "Reading formats")."""
    candidates = manifest["candidates"]
    return bool(candidates) and all(candidate.get("reading_format") and not format_ranked(candidate, manifest) for candidate in candidates)


def compared_not_ranked(manifest):
    """The line that ends the decision when some candidates are ranked and others are not because of their format; nothing when none is (FR-11)."""
    names = [candidate["name"] for candidate in manifest["candidates"] if format_unranked(candidate, manifest)]
    if not names:
        return []
    return [f"Compared, not ranked: {', '.join(names)} (a reading format other than v7-lines, or a --formats variant).", ""]


def roles_of(entry, manifest):
    """A candidate entry's role servers, `{role: {"url", "provider", ...}}`: its `roles` when the run recorded them, else (a run from before per-role servers) each role
    that names a model on the run's `base_url` with `lmstudio` (docs/evals.md "Model servers")."""
    if entry.get("roles"):
        return entry["roles"]
    return {role: {"url": tidy(manifest.get("base_url")), "provider": "lmstudio"} for role in ROLES if entry.get(role)}


def server_changes(entry, manifest, before, previous_manifest):
    """The note for a candidate whose vision or reasoning role changed server URL or provider since the previous run (FR-23): `Servers changed: vision from <url>
    (<provider>) to <url> (<provider>); reasoning from …`, or None. Thinking and temperature are not compared."""
    now, then = roles_of(entry, manifest), roles_of(before, previous_manifest)
    parts = []
    for role in ROLES:
        if role in now and role in then:
            old, new = (tidy(then[role]["url"]), then[role]["provider"]), (tidy(now[role]["url"]), now[role]["provider"])
            if old != new:
                parts.append(f"{role} from {old[0]} ({old[1]}) to {new[0]} ({new[1]})")
    return f"Servers changed: {'; '.join(parts)}." if parts else None


def server_notes(manifest, previous_manifest):
    """`{candidate name: note}` for each candidate present in both runs whose role servers changed; `summary.json` never reads it."""
    before = {candidate["name"]: candidate for candidate in previous_manifest["candidates"]}
    notes = {candidate["name"]: server_changes(candidate, manifest, before[candidate["name"]], previous_manifest)
             for candidate in manifest["candidates"] if candidate["name"] in before}
    return {name: note for name, note in notes.items() if note}


def reload_note(entry, manifest):
    """The sentence for a documents candidate split across LM Studio and an `openai` server (OD-7, S-5, FR-23): LM Studio is emptied before each request to the
    `openai` server, so its wall time holds a reload per case. None for any other candidate and for a replay, whose entry carries the baseline's vision role
    beside the replay's reasoning role and which sends no vision request."""
    if stage_run(manifest):
        return None
    roles = roles_of(entry, manifest)
    if len(roles) < 2 or {value["provider"] for value in roles.values()} != {"lmstudio", "openai"}:
        return None
    url = next(value["url"] for value in roles.values() if value["provider"] == "openai")
    return f"Wall time includes a model reload per case: LM Studio is emptied before each request to {tidy(url)}."


def temperature_note(entry, manifest):
    """`Temperature: <t> (this candidate's own; the run's is <r>).` when the candidate's effective temperature differs from the run's (G-6); None otherwise, and for a run
    from before per-candidate sampling."""
    own, run = (entry.get("sampling") or {}).get("temperature"), (manifest.get("sampling") or {}).get("temperature")
    if own is None or run is None or own == run:
        return None
    return f"Temperature: {own} (this candidate's own; the run's is {run})."


def format_decision():
    return ["## Decision", "", "**Format comparison: no model is ranked.**", "",
            "Each candidate ran once per reading format, as <candidate>@<format>. The formats are measured and compared, never ranked: "
            "the choice is made from the numbers below and recorded in the reading spec.", ""]


def leaderboard(manifest, results):
    """One row per candidate, in the config's order: no ranking or winner is computed here (docs/evals.md)."""
    out = ["## Leaderboard", "", "| Candidate | Cases passed | Mean score | Fields wrong of checked | Rows found | First answers valid "
           "| Every repeat / any repeat | Score spread | Failed to process | Time p50 / p95 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for candidate in manifest["candidates"]:
        stats = results.get(candidate["name"])
        if stats is None:
            continue
        cells = [cell for kind in stats["fields"].values() for cell in kind.values()]
        wrong, checked = sum(cell["wrong"] for cell in cells), sum(cell["checked"] for cell in cells)
        consistency, rows, first = stats["consistency"], stats["rows"], stats["first_try"]
        repeats = consistency["repeats"]
        failed = sum(count for status, count in stats["status"].items() if status not in ("ok", "split", "not_scored"))
        out.append(f"| {candidate['name']} | {len(stats['passed_cases'])} of {consistency['cases']} | "
                   f"{'—' if stats['mean_score'] is None else f'{stats['mean_score']:.1%}'} | {wrong} of {checked} | "
                   f"{f'{rows['matched']} of {rows['expected']}' if rows['scored'] else '—'} | {first['valid']} of {first['of']} | "
                   f"{f'{consistency['pass_all']} / {consistency['pass_any']} (of {repeats})' if repeats > 1 else '—'} | "
                   f"{'—' if consistency['score_spread'] is None else consistency['score_spread']} | {failed} of {stats['runs'] - stats['status']['not_scored']} | "
                   f"{percentile(stats['wall'], .5)} s / {percentile(stats['wall'], .95)} s |")
    return out + ["", "Cases passed counts the first repeat. Mean score is the share of checked fields and expected rows that came out "
                  "right, with unprocessed documents scoring 0. A valid answer is a document that was read and extracted.", ""]


def percent(part, whole):
    return f"{part / whole:.1%}" if whole else "—"


def reader_comparison(stats):
    """docs/evals.md "The two table readers": the old reader and the table engine side by side, on the text-PDF statements of this run."""
    counts = stats["readers"]
    if not counts["engine"]["documents"]:
        return []
    out = ["", f"Text-PDF statements read by the old reader and by the table engine, side by side ({counts['engine']['documents']} statements, "
           "read from the saved reading with no model; more exact rows and more reconciled statements are better):", "",
           "| Reader | Printed rows recorded exactly (date, amount, direction) | Statements that reconcile | Unplaced lines | Counted and left out | Reader failed |",
           "|---|---|---|---|---|---|"]
    for reader in READERS:
        each = counts[reader]
        unplaced = each["unplaced"] if reader == "engine" else "n/a"
        out.append(f"| {READER_NAMES[reader]} | {each['exact']} of {each['rows']} ({percent(each['exact'], each['rows'])}) | "
                   f"{each['reconciled']} of {each['reconcilable']} ({percent(each['reconciled'], each['reconcilable'])}) | {unplaced} | "
                   f"{each['dropped']} | {each['failed']} |")
    return out + ["", "Exact means the date and the signed amount both equal the printed row's. Reconciles means the recorded rows take the "
                  "opening balance to the closing balance. Unplaced lines are printed lines the engine found no column for and listed for review; "
                  "the old reader names none, and what it never took for a row is in no count. Counted and left out is what each reader "
                  "itself counted as read but not recorded (rejected rows, undated rows and, for the engine, unplaced lines), so it is not "
                  "comparable between the two."]


def pay_comparison(stats):
    """docs/evals.md "The two table readers": the pay engine's counts on the text-PDF pay stubs of this run, and its guesses by kind."""
    counts = stats["pay_readers"]
    if not counts["engine"]["documents"]:
        return []
    out = ["", f"Text-PDF pay stubs read by the pay engine ({counts['engine']['documents']} files, "
           f"{counts['engine']['stubs']} stubs, read from the saved reading with no model; more exact values, more stubs whose checks hold and fewer "
           "sent to review are better):", "",
           "| Reader | Pay values recorded exactly | Left out | Stubs whose checks hold | Stubs sent to review | Files split right | Unplaced lines | Reader failed |",
           "|---|---|---|---|---|---|---|---|"]
    for reader in PAY_READERS:
        each = counts[reader]
        out.append(f"| {READER_NAMES_PAY[reader]} | {each['exact']} of {each['values']} ({percent(each['exact'], each['values'])}) | {each['left_out']} | "
                   f"{each['checks_held']} of {each['checkable']} | {each['to_review']} of {each['stubs']} | "
                   f"{each['split_right']} of {each['documents']} | {each['unplaced']} | {each['failed']} |")
    out += ["", "Exact means the value in the this-period or year-to-date column equals the answer, matched to the answer's line by its label. Left out is "
            "an answer value the reader placed nowhere. Checks hold means every this-period value was placed and they add up to the answers' gross and "
            "net pay. Stubs sent to review are the stubs the engine's records put in To check. Split right means the engine made as many parts as "
            "the file has stubs, each holding its stub's net pay. Unplaced lines are printed lines the engine found no column for and listed."]
    return out + guess_line(stats)


def guess_line(stats):
    guesses = stats["guesses"]
    made = {kind: guesses[kind] for kind in guess_kinds(stats) if guesses[kind]["made"]}
    return ["", "Guesses the engine made: " + (", ".join(f"{kind} {each['right']} right of {each['made']}" for kind, each in made.items()) if made else "none")
            + ". A guess is right when the values it chose equal the answers."]


def bill_comparison(stats):
    """docs/evals.md "The two table readers": the bill engine's counts on the text-PDF bills of this run (its guesses are listed once, with the pay engine's)."""
    counts = stats["bill_readers"]
    if not counts["engine"]["documents"]:
        return []
    out = ["", f"Text-PDF bills read by the bill engine ({counts['engine']['documents']} files, "
           f"{counts['engine']['lines']} charge lines, read from the saved reading with no model; more exact lines, more bills whose checks hold and fewer "
           "sent to review are better):", "",
           "| Reader | Charge lines recorded exactly | Left out | Bills whose checks hold | Bills sent to review | Files split right | Files that split | Split reasons raised "
           "| Unplaced lines | Reader failed |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for reader in BILL_READERS:
        each = counts[reader]
        out.append(f"| {READER_NAMES_BILL[reader]} | {each['exact']} of {each['lines']} ({percent(each['exact'], each['lines'])}) | {each['left_out']} | "
                   f"{each['checks_held']} of {each['checkable']} | {each['to_review']} | {each['split_right']} of {each['files_split']} | "
                   f"{each['files_split']} | {each['split_review']} | {each['unplaced']} | {each['failed']} |")
    out += ["", "Exact means the charge cell equals the answer's line total (a credit by magnitude), matched to the answer's line by amount. Left out is an answer "
            "line the reader placed nowhere. Checks hold means every line was placed and they add up to the answers' new charges. Bills sent to review are "
            "the bills the engine's records put in To check. Files that split are files that hold several bills or that the split rule cut into several; split right "
            "means the rule made as many parts as the file has bills, each holding its bill's amount due. Split reasons raised are the files where the rule "
            "named a doubt (FR-129). Unplaced lines are printed lines the engine found no column for and listed."]
    return out + ([] if stats["pay_readers"]["engine"]["documents"] else guess_line(stats))


def receipt_table_comparison(stats):
    """docs/evals.md "The two table readers": the item engine's counts on the text-PDF receipts and invoices of this run (its guesses are listed once, with the pay and
    bill engines')."""
    counts = stats["receipt_tables"]
    if not counts["engine"]["documents"]:
        return []
    out = ["", f"Text-PDF receipts and invoices read by the item engine ({counts['engine']['documents']} files, "
           f"{counts['engine']['lines']} lines, read from the saved reading with no model; more exact lines and more documents whose checks hold are better):", "",
           "| Reader | Lines recorded exactly | Left out | Documents whose checks hold | Documents sent to review | Files split right | Files that split | Unplaced lines "
           "| Reader failed |", "|---|---|---|---|---|---|---|---|---|"]
    for reader in RECEIPT_TABLE_READERS:
        each = counts[reader]
        out.append(f"| {READER_NAMES_RECEIPT[reader]} | {each['exact']} of {each['lines']} ({percent(each['exact'], each['lines'])}) | {each['left_out']} | "
                   f"{each['checks_held']} of {each['checkable']} | {each['to_review']} | {each['split_right']} of {each['files_split']} | "
                   f"{each['files_split']} | {each['unplaced']} | {each['failed']} |")
    out += ["", "Exact means the line's amount equals the answer's line total (a receipt's signed, an invoice's by magnitude), matched to the answer's line by amount. "
            "Left out is an answer line the engine placed nowhere. Checks hold means every line was placed and a receipt's item rows add up to its answers' subtotal "
            "(an invoice's lines to its total). Documents sent to review are the receipts and invoices the engine's records put in To check. Files that split are "
            "files that hold several invoices or that the split rule cut into several; split right means the rule made as many parts as the file has invoices, each "
            "holding its invoice's total. Unplaced lines are printed lines the engine found no column for and listed."]
    return out + ([] if stats["pay_readers"]["engine"]["documents"] or stats["bill_readers"]["engine"]["documents"] else guess_line(stats))


def investment_table_comparison(stats):
    """docs/evals.md "The two table readers": the holding engine's counts on the text-PDF investment statements of this run (its guesses are listed once, with the other engines')."""
    counts = stats["investment_tables"]
    if not counts["engine"]["documents"]:
        return []
    out = ["", f"Text-PDF investment statements read by the holding engine ({counts['engine']['documents']} files, "
           f"{counts['engine']['holdings']} holdings, read from the saved reading with no model; more exact holdings and more accounts whose checks hold are better):", "",
           "| Reader | Holdings recorded exactly | Left out | Accounts whose checks hold | Products that hold | Documents sent to review | Files split right | Files that split "
           "| Unplaced lines | Reader failed |", "|---|---|---|---|---|---|---|---|---|---|"]
    for reader in INVESTMENT_TABLE_READERS:
        each = counts[reader]
        out.append(f"| {READER_NAMES_INVESTMENT[reader]} | {each['exact']} of {each['holdings']} ({percent(each['exact'], each['holdings'])}) | {each['left_out']} | "
                   f"{each['checks_held']} of {each['checkable']} | {each['products_held']} | {each['with_issues']} | {each['split_right']} of {each['files_split']} | "
                   f"{each['files_split']} | {each['unplaced']} | {each['failed']} |")
    out += ["", "Exact means a holding's value equals the answer's and, where the answer gives a quantity, the printed quantity does too. Left out is an answer holding the engine "
            "placed nowhere right. Checks hold means every holding was placed and the placed values and accrued interest add up to the answers' ending value. Products that hold "
            "are exact holdings whose printed quantity, price and value agree within the price's rounding. Documents sent to review are the files the engine's records put in "
            "To check. Files that split are files that hold several accounts or that the split rule cut into several; split right means the rule made as many parts as the "
            "file has accounts, each with its account's ending value. Unplaced lines are printed lines the engine found no column for and listed."]
    return out + ([] if any(stats[name]["engine"]["documents"] for name in ("pay_readers", "bill_readers", "receipt_tables")) else guess_line(stats))


def receipt_rows(stats):
    """docs/evals.md "Receipt items on their printed row": whether the reading kept each checked item's name and price on one line."""
    counts = stats["receipt_rows"]
    if not counts["documents"]:
        return []
    return ["", f"Receipt items on their printed row ({counts['documents']} receipts with checked items, counted from the reading's lines with no model): "
            f"{counts['on_row']} of {counts['items']} items ({percent(counts['on_row'], counts['items'])}) read with their price on the same line; "
            f"{counts['split_rows']} split from their price (the price on a line of its own, within two lines of the name); {counts['amount_only']} whose "
            f"price was read but whose name was found nowhere near it; {counts['amount_missing']} whose price was read on no line. "
            f"{counts['receipts_whole']} of {counts['documents']} receipts kept every item whole"
            + (f"; {counts['failed']} could not be counted." if counts["failed"] else ".")]


def tax_markdown(results):
    names = [name for name, stats in results.items() if "receipt_tax" in stats]
    if not names:
        return []
    columns = []
    for name in names:
        tax = results[name]["receipt_tax"]
        coverage = tax["coverage"]
        values = {}
        for field, counts in {"marks": tax["marks"], **tax["components"]}.items():
            values[stage_report.LABELS["tax_" + field]] = f"{counts['right']}/{counts['checked']}" if counts["checked"] else "not checked"
        for field in ("expected", "predicted", "missing", "extra"):
            values["Lines " + field] = str(tax["lines"][field]) if "lines" in tax else "not checked"
        for field in ("checked", "predicted", "missing", "right"):
            values["Coverage " + field] = str(coverage[field])
        values["Coverage accuracy"] = (f"{coverage['right']}/{coverage['predicted']}" if coverage["predicted"] else
                                       "unavailable" if coverage["checked"] else "not checked")
        columns.append(values)
    rows = [(field, [column[field] for column in columns]) for field in columns[0]]
    return ["## Receipt tax evidence", "", "Marks and line values show right / checked.", ""] + stage_report.table(names, rows) + [""]


def reasoning_markdown(manifest, results, unscored):
    """A reasoning replay's own sections (FR-06 - FR-08, FR-24): the same saved handoffs went to each reasoning candidate; the cases each one was scored on, and the
    cases that were not sent (incompatible handoff, missing artifact) with their reasons. No model is ranked, and no count says why a candidate did better or worse."""
    out = ["## Decision", "", "**Reasoning replay: no model is ranked.**", "",
           f"Each captured variant of run {manifest['replay_of']} was replayed apart: its saved reading went through the app's own extraction with each reasoning candidate "
           "below, after the handoff recomputed from it was checked to equal the handoff in use. No vision model was configured or called. The candidates are measured on "
           "the same handoffs and compared by the counts below, never ranked.", ""]
    if manifest.get("test_cases"):
        out += [stage_report.SENTENCE, ""]
    out += ["## Reasoning candidates on the saved readings", "", "| Candidate | Reasoning model | Cases run | Scored | Not scored |", "|---|---|---|---|---|"]
    for candidate in manifest["candidates"]:
        stats = results.get(candidate["name"])
        if stats is None:
            continue
        counts = unscored.get(candidate["name"])
        statuses = ", ".join(f"{count} {status}" for status, count in stats["status"].most_common())
        sent = sum(count for status, count in stats["status"].items() if status != "not_scored")
        left = stats["runs"] - sent
        out.append(f"| {candidate['name']} | `{candidate['reasoning']}` | {stats['runs']} ({statuses}) | {sent} of {stats['runs']} | {left} of {stats['runs']}"
                   + (f" ({stage_report.replay_text(counts)})" if counts and left else "") + " |")
    out.append("")
    return out


def replay_markdown(manifest, results, stages, measures, ab, unscored):
    """A replay's report: what was replayed, the one-stage A/B (never a ranking), what was not scored, the scorecard of the stages it recomputed."""
    out = [f"# Eval run {manifest['run_id']}", "",
           f"Replay of run {manifest['replay_of']}, stage **{manifest['stage']}**, {manifest['cases']} cases, repeated {manifest['repeat']}×. Code {manifest['git']}. "
           "Private: this report lists case IDs and error kinds; share summary.json instead.", ""]
    if manifest["stage"] == "reasoning":
        out += reasoning_markdown(manifest, results, unscored or {})
        out += tax_markdown(results)
    else:
        out += stage_report.stage_decision(manifest)
        out += stage_report.ab_markdown(manifest, ab or [], unscored or {}, results)
    if measures:
        out += stage_report.scorecard_markdown(manifest, measures, stages)
    for candidate in manifest["candidates"]:
        stats = results.get(candidate["name"])
        if stats is None:
            continue
        statuses = ", ".join(f"{count} {status}" for status, count in stats["status"].most_common())
        out += [f"## {candidate['name']}", "", f"- Cases replayed: {stats['runs']} ({statuses}).", ""]
        if stages and candidate["name"] in stages:
            out += stage_table(stages[candidate["name"]]) + [""]
    return "\n".join(out)


def markdown(manifest, results, regressions, previous, stages=None, measures=None, ab=None, unscored=None, notes=None):
    if stage_run(manifest):
        return replay_markdown(manifest, results, stages, measures, ab, unscored)
    out = [f"# Eval run {manifest['run_id']}", "",
           f"Split **{manifest['split']}**, {manifest['cases']} cases, repeated {manifest['repeat']}×. Code {manifest['git']}, "
           f"{manifest['extraction_version']}, {manifest['vision_version']}. Private: this report lists case IDs and error kinds; "
           "share summary.json instead.", ""]
    if "sampling" in manifest:  # Runs from before sampling overrides used the app's own: temperature 0.1, no seed, enforced schema.
        sampling = manifest["sampling"]
        out += [f"Sampling: temperature {sampling['temperature']}, seed {sampling['seed'] if sampling['seed'] is not None else 'none'}, "
                f"schema {'enforced' if sampling['schema_enforced'] else 'in the prompt only'}.", ""]
    table = leaderboard(manifest, results)
    out += ["## Results", *table[1:]] if known_good_run(manifest) else table  # A known-good run ranks nothing: its table is not a leaderboard.
    out += tax_markdown(results)
    settings = decision_rules(manifest.get("decision"))  # Runs from before the decision rule used its defaults.
    if vision_only_run(manifest):  # Every document stops after the handoff, so there is no extraction to rank.
        out += ["## Decision", "", "**Vision-only capture: no model is ranked.**", "",
                "Each document was read and stopped after the handoff; no reasoning model was used, so nothing was extracted or graded.", ""]
    elif donated_run(manifest):
        out += donated_decision()
    elif known_good_run(manifest):
        out += known_good_decision(manifest)
    else:
        out += format_decision() if format_run(manifest) else decision_markdown(decide(decision_rows(manifest, results), settings), settings) + compared_not_ranked(manifest)
    summaries = {name: {"runs": stats["runs"], "valid": stats["status"]["ok"] + stats["status"]["split"], "failures": stats["failures"],
                        "first_try": (stats["first_try"]["valid"], stats["first_try"]["of"]), "score": stats["mean_score"] or 0.0}
                 for name, stats in results.items()}
    out += schema_comparison(schema_pairs(manifest, summaries))
    if measures:
        out += stage_report.vision_candidates_markdown(manifest, measures)
        out += stage_report.scorecard_markdown(manifest, measures, stages)
    for candidate in manifest["candidates"]:
        stats = results.get(candidate["name"])
        if stats is None:
            continue
        identity = candidate.get("identity", {})
        out += [f"## {candidate['name']}", "",
                ("Known-good input (not ranked): no vision model, " if known_good_name(candidate["name"]) else
                 "Donated readings (not ranked): no vision model, " if donated_name(candidate["name"]) else
                 f"Vision `{candidate['vision']}` ({identity.get('vision', {}).get('quantization', 'unknown')}), ")
                + (f"reasoning `{candidate['reasoning']}` ({identity.get('reasoning', {}).get('quantization', 'unknown')})." if candidate["reasoning"]
                   else "no reasoning model (vision only)."), ""]
        if candidate.get("reading_format"):
            out += [f"Reading format: {candidate['reading_format']} ({READING_FORMATS[candidate['reading_format']]}).", ""]
        if temperature_note(candidate, manifest):
            out += [temperature_note(candidate, manifest), ""]
        statuses = ", ".join(f"{count} {status}" for status, count in stats["status"].most_common())
        out += [f"- Runs: {stats['runs']} ({statuses}). Document type right in {stats['type']['correct']} of {stats['runs']}.",
                f"- Fully checked documents: {stats['documents']['fully_checked']}; read perfectly: {stats['documents']['perfect']}."]
        consistency = stats["consistency"]
        if consistency["repeats"] > 1:
            out.append(f"- Consistency over {consistency['repeats']} repeats: {consistency['pass_all']} of {consistency['cases']} cases passed "
                       f"every time (pass^{consistency['repeats']}); {consistency['pass_any']} passed at least once (pass@{consistency['repeats']}); "
                       f"a case's score varies by {consistency['score_spread']} on average (standard deviation, 0 to 1).")
        first, sums, attempts = stats["first_try"], stats["arithmetic"], stats["attempts"]
        out.append(f"- First answers valid without a correction turn: {first['valid']} of {first['of']}. "
                   f"{attempts['calls']} model calls, {attempts['follow_ups']} correction turns, {attempts['truncated']} cut off at the token limit.")
        if sums["of"]:
            out.append(f"- The model's own numbers add up (rows to totals, pay lines to gross and net) in {sums['consistent']} of {sums['of']} documents.")
        if stats["failures"]:
            out.append("- Why documents failed: " + ", ".join(f"{count} {kind}" for kind, count in stats["failures"].most_common()) + ".")
        out += ["", "| Document | Field | Wrong of checked | Accuracy (95% interval) | Errors | Donor fixed: wrong of |", "|---|---|---|---|---|---|"]
        for kind in DOCUMENT_TYPES:
            for field in CRITICAL[kind]:
                cell = stats["fields"].get(kind, {}).get(field)
                if not cell or not cell["checked"]:
                    continue
                low, high = wilson(cell["checked"] - cell["wrong"], cell["checked"])
                errors = ", ".join(f"{error} {count}" for error, count in cell["errors"].most_common()) or "—"
                fixed = cell["by_state"].get("fixed")
                small = " (small sample)" if cell["checked"] < 20 else ""
                out.append(f"| {kind} | {field} | {cell['wrong']} of {cell['checked']} | {low:.0%}–{high:.0%}{small} | {errors} | "
                           f"{f'{fixed[1]} of {fixed[0]}' if fixed else '—'} |")
        rows = stats["rows"]
        if rows["scored"]:
            precision = f"{rows['matched']} of {rows['predicted']}" if rows["predicted"] else "—"
            out += ["", f"Rows over {rows['scored']} documents with a complete row list: {rows['matched']} of {rows['expected']} found; "
                    f"{precision} listed rows were real; {rows['missing']} missing, {rows['extra']} extra, {rows['duplicate']} duplicated, "
                    f"{rows['description_errors']} with a wrong description."]
        out += reader_comparison(stats)
        out += pay_comparison(stats)
        out += bill_comparison(stats)
        out += receipt_table_comparison(stats)
        out += investment_table_comparison(stats)
        out += receipt_rows(stats)
        if stages and candidate["name"] in stages:
            out += stage_table(stages[candidate["name"]])
        out += ["", "| Stratum | Value | Cases passed | Fields wrong of checked |", "|---|---|---|---|"]
        for dimension in ("document_type", "source_kind", "pages", "tag"):
            for value, stratum in sorted(stats["strata"].get(dimension, {}).items()):
                out.append(f"| {dimension} | {value} | {stratum['passed']} of {stratum['cases']} | {stratum['wrong']} of {stratum['checked']} |")
        wall = stats["wall"]
        out += ["", f"Time per document: median {percentile(wall, .5)} s, 95th percentile {percentile(wall, .95)} s (whole pipeline). "
                f"{stats['tokens']['model_calls']} model calls, {stats['tokens']['prompt_tokens']} prompt and {stats['tokens']['completion_tokens']} completion tokens."]
        if reload_note(candidate, manifest):
            out += ["", reload_note(candidate, manifest)]
        diff = regressions.get(candidate["name"])
        if previous:
            changed = (notes or {}).get(candidate["name"])
            out += ["", f"Compared with {previous}: newly failing {', '.join(diff['newly_failing']) if diff and diff['newly_failing'] else 'none'}; "
                    f"newly passing {', '.join(diff['newly_passing']) if diff and diff['newly_passing'] else 'none'}." + (f" {changed}" if changed else "")]
        if stats["failed_cases"]:
            out += ["", "Cases that did not pass (first repeat): " + ", ".join(sorted(stats["failed_cases"])) + "."]
        out.append("")
    out += ["Accuracy counts only documents that were read and extracted; the others are counted by status above. "
            "A pass means every checked field is right and, where the row list was confirmed complete, every row is found once. "
            "Few or no errors in a small sample does not show that errors are rare. Results from different people's documents are "
            "different workloads, not a controlled comparison: compare models on the same run.", ""]
    return "\n".join(out)
