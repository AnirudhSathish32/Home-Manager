"""SC-198: nothing else changes (specs/pdf-table-engine-table-finder/test-contract.md; plan P10).

The characterization baseline (tests/table_finder_data/baseline.json, written once on START_HEAD by tests/table_finder_baseline.py and never regenerated) is
compared field by field with what the changed code captures of the same synthetic files, recorded the same way (the baseline script's own capture functions:
CH-5, every named engine-read fixture and every file of the five generators at the committed seeds; CH-6, the old reader). Every difference is sorted into one
category of the plan's P10 and printed with its fixture (or generator and case), field, baseline value and new value:

    (a) expected          a `-layout-table-` table id gone from a request's `reported_tables` (and the key that held only those ids); the headings sentence
                          gone from a request whose context now holds no engine or vision table.
    (b) R5 / U2 / G3      an engine-read statement's header field differing only in its evidence or references, the recorded value and status equal. A
                          header VALUE or STATUS difference is a STOP (`bstop`).
    (c) FR-202 (G1-ext)   on a file whose requests carried the printed grid, a request's line ids or the number of rows requests differ.
    (c') consequences     on a file with a (c) difference, a difference in a record's evidence only (quote, citation line id, locator line ids / quotes)
                          where the cited value it belongs to is recorded equal; each is printed with the word texts the old and new ids resolve to.
    (d) H6                one of the two grid-row coverage notes gone from a statement.
    (g) added by P5       the run result's top-level key `engine_tables` (plan P5, G8; FR-207), absent from the baseline and now a list: exactly the path
                          `result.engine_tables`, decided before any other rule; the key anywhere else is sorted as before. Counted and listed per file.
    (e) anything else on a file with no (c) difference: a defect in SL-02 to fix, never a baseline edit.
    (f) anything else on a (c) file: a STOP for the human.

A difference passes only when it matches the letter of its category; the guard never reclassifies. The four new fixtures (CF-GRID, CF-LABEL, TX-1099, LN-GRID)
and ST-FAULT change on purpose (SC-190 – SC-193); of those only the saved reading (layout sha256 and PDF_VERSION, FR-208) is compared here. CH-7 is SC-196's.
"""

from collections import Counter
import json
from pathlib import Path
import re
import subprocess

import pytest

from home_manager.documents.pdf_reader import read_result
from model_server import start_model_server
from test_pdf_imports import no_network  # noqa: F401  C-net: autouse, nothing here connects to a non-loopback address.
import table_finder_baseline as tfb

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tests" / "table_finder_data" / "baseline.json"
START_HEAD = "b6628f68391004fcbf0f291350df27737d7d185c"  # The commit the baseline was captured on.
NAMED = ("S", "S+DAILY", "W", "BL-UTIL", "RC-ONLINE", "IN-BROK", "PS")
CHANGED_BY_DESIGN = ("CF-GRID", "CF-LABEL", "TX-1099", "LN-GRID", "ST-FAULT-RIGHT", "ST-FAULT-BAL", "ST-FAULT-DIR")
STATEMENTS = ("bank_statement", "credit_card_statement")
# The requests whose line ids FR-202 may change: Classification of every text PDF, a bank / card statement's summary and its rows requests (`whole` instead
# of `table_summary`, `chunks` instead of `paystub_chunks`).
C_SCHEMAS = ("Classification", "BankStatementSummary", "CreditCardStatementSummary", "Transactions")
GRID_ROW_NOTES = re.compile(r"Several extracted records cite the same native table row; check for duplicate records\."
                            r"|\d+ native table row\(s\) were not accounted for in the extracted fields; review the source tables\.")
LOCATOR_PARTS = ("cells", "cell_ids", "line_ids", "quotes", "word_ids")
GATE = ("e", "f", "bstop")  # The categories that fail the guard.
ADDED_BY_P5 = ("result", "engine_tables")  # The one key SL-04 adds to the saved run result on purpose.


class Item:
    """One difference: its category, the file (fixture, or generator and case), the field, and the baseline and new values."""

    def __init__(self, category, file, field, old, new, note="", words=None):
        self.category, self.file, self.field, self.old, self.new, self.note, self.words = category, file, field, old, new, note, words

    def __str__(self):
        text = f"({self.category}) {self.file} :: {self.field}\n      baseline: {short(self.old)}\n      new:      {short(self.new)}"
        if self.note:
            text += f"\n      {self.note}"
        for label, resolved in (self.words or {}).items():
            text += f"\n      {label}: {short(resolved, 600)}"
        return text


def short(value, limit=300):
    if isinstance(value, list) and len(value) > 6 and all(isinstance(item, str) for item in value):
        value = f"[{len(value)} ids: {value[0]} … {value[-1]}]"
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return text if len(text) <= limit else text[:limit] + f"… ({len(text)} characters)"


# --- What the changed code captures ------------------------------------------------------------------------------------------------------------------------------

def id_texts(evidence):
    """id -> the text of the words it resolves to through the saved layout (a line id, a printed cell id, a printed row id), in word order."""
    found = {}
    resolved = tfb.resolver(evidence)
    for number, page in enumerate(evidence.pages, 1):
        if page.layout is None:
            continue
        words = {word.id: word.text for word in page.layout.words}
        for name, word_ids in resolved.items():
            if name.startswith(f"page-{number}-"):
                found[name] = " ".join(words.get(word_id, f"<{word_id}>") for word_id in word_ids)
    return found


def capture_current(state):
    """The changed code's capture: {"files": {key: capture}, "texts": {key: id -> words}, "old": the CH-6 capture}. Keys: `named/S`, `generated/bill/case7`…
    The saved layouts are the baseline's (their sha256 is compared), so the words an id resolves to are the same for the baseline's ids and the new ones."""
    kept = {}
    original = tfb.capture

    def resolving(store, service, parse_id, extraction, requests):
        captured = original(store, service, parse_id, extraction, requests)
        kept[id(captured)] = (captured, id_texts(read_result(service.get(parse_id)["result"])))
        return captured
    tfb.capture = resolving
    try:
        fixtures = tfb.new_fixtures(state)
        engines, _ = tfb.named(state)
        generated = tfb.capture_generated(state)
        old = tfb.capture_old_readers(state)
    finally:
        tfb.capture = original
    files = {f"named/{name}": captured for name, captured in {**engines, **{name: fixtures[name] for name in CHANGED_BY_DESIGN}}.items()}
    for kind, cases in generated.items():
        for case, captured in cases.items():
            files[f"generated/{kind}/{case}"] = captured
    return {"files": files, "texts": {key: kept[id(captured)][1] for key, captured in files.items() if id(captured) in kept}, "old": old}


def baseline_files(baseline):
    """The baseline's counterpart of capture_current's `files`."""
    files = {f"named/{name}": baseline["ch5"]["named"][name] for name in (*NAMED, "CF-GRID", "CF-LABEL", "TX-1099", "LN-GRID")}
    files.update({f"named/{name}": baseline["ch3"][name] for name in CHANGED_BY_DESIGN if name.startswith("ST-FAULT")})
    for kind, cases in baseline["ch5"]["generated"].items():
        for case, captured in cases.items():
            files[f"generated/{kind}/{case}"] = captured
    return files


# --- Sorting the differences --------------------------------------------------------------------------------------------------------------------------------------

def walk(old, new, path=()):
    """(path, old, new) for each leaf difference: dicts by key, lists of equal length by position; anything else is one difference."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(set(old) | set(new)):
            if key not in old:
                yield (*path, key), None, new[key]
            elif key not in new:
                yield (*path, key), old[key], None
            else:
                yield from walk(old[key], new[key], (*path, key))
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for index, (before, after) in enumerate(zip(old, new)):
            yield from walk(before, after, (*path, index))
    elif old != new:
        yield path, old, new


def at(value, path):
    for step in path:
        try:
            value = value[step]
        except (KeyError, IndexError, TypeError):
            return None
    return value


def request_items(file, old, new):
    """The differences between the requests of one file (category `x`: anything the accepted categories do not cover; the file decides e or f)."""
    items = []
    by_schema = lambda requests: {schema: [(index, request) for index, request in enumerate(requests) if request["schema"] == schema]  # noqa: E731
                                  for schema in dict.fromkeys(request["schema"] for request in requests)}
    olds, news = by_schema(old), by_schema(new)
    carried = any(request["grid_tables"] for request in old)  # (c) is about a file whose requests carried the printed grid before.
    for schema in dict.fromkeys([*olds, *news]):
        before, after = olds.get(schema, []), news.get(schema, [])
        if len(before) != len(after):
            items.append(Item("c" if carried and before and schema in C_SCHEMAS else "x", file, f"requests: the number of {schema} requests", len(before), len(after)))
        for (index, was), (_, now) in zip(before, after):
            where = f"requests[{index}] {schema}"
            printed = bool(was["grid_tables"])
            if was["lines"] != now["lines"]:
                items.append(Item("c" if carried and schema in C_SCHEMAS else "x", file, f"{where}: line ids", was["lines"], now["lines"]))
            if was["reported_tables"] != now["reported_tables"]:
                items.append(Item("x", file, f"{where}: reported_tables (the tables that are not printed grids)", was["reported_tables"], now["reported_tables"]))
            if was["grid_tables"] != now["grid_tables"]:
                items.append(Item("a" if printed and not now["grid_tables"] else "x", file, f"{where}: printed grid table ids", was["grid_tables"], now["grid_tables"]))
            if was["content_keys"] != now["content_keys"]:
                gone = printed and not was["reported_tables"] and "reported_tables" in was["content_keys"] \
                    and [key for key in was["content_keys"] if key != "reported_tables"] == now["content_keys"]  # The key held only the grids' ids.
                items.append(Item("a" if gone else "x", file, f"{where}: content keys", was["content_keys"], now["content_keys"]))
            expected = was["headings_sentence"] and bool(now["reported_tables"])  # Exactly where the baseline had it and the context holds an engine or vision table.
            if now["headings_sentence"] != expected:
                items.append(Item("x", file, f"{where}: the headings sentence", was["headings_sentence"], now["headings_sentence"],
                                  "present exactly where the baseline had it and the context holds an engine or vision table"))
            elif was["headings_sentence"] != now["headings_sentence"]:
                items.append(Item("a", file, f"{where}: the headings sentence", was["headings_sentence"], now["headings_sentence"], "the request's context holds no engine or vision table"))
    return items


def is_header_evidence(path):
    return path[:2] == ("result", "header") and len(path) >= 4 and path[3] == "evidence"


def is_statement_reference(path, old):
    """A statement's header locator or reference: `summary_cell_evidence`, the normalized record's locator (line ids, quotes, cells) and the statement's own
    evidence link (not a transaction's)."""
    if path[:2] == ("result", "summary_cell_evidence"):
        return True
    if path[:3] == ("result", "normalized", "locator") or (path[:3] == ("result", "normalized", "details") and "locator" in path):
        return True
    return path[0] == "evidence_links" and len(path) > 3 and path[2] == "locator" and path[3] in LOCATOR_PARTS and at(old, path[:2])["record_type"] == "statement"


def evidence_prefix(path):
    """The record an evidence-only difference belongs to: the path up to its first `evidence` / `locator` step (None when it is not an evidence path)."""
    for index, step in enumerate(path):
        if step == "evidence" or (step == "locator" and len(path) > index + 1 and path[index + 1] in ("line_ids", "quotes")):
            return path[:index]
    return None


def named_ids(texts, *values):
    """The ids (line, cell, row) these values name, in order, that the saved layout resolves."""
    found = []

    def collect(value):
        if isinstance(value, str) and value in texts:
            found.append(value)
        elif isinstance(value, list):
            for child in value:
                collect(child)
        elif isinstance(value, dict):
            collect(tfb.ids_in(value))
    for value in values:
        collect(value)
    return list(dict.fromkeys(found))


def gone_grid_row_notes(was, now):
    """True when `now` is `was` less some of the two grid-row coverage notes (and nothing else)."""
    removed = [note for note in was if note not in now]
    return bool(removed) and [note for note in was if note in now] == now and all(GRID_ROW_NOTES.fullmatch(str(note)) for note in removed)


def is_added_by_p5(path, was, now, old):
    """(g): exactly the top-level key `result.engine_tables`, missing from the baseline's result and a list now. Nothing deeper or elsewhere matches."""
    return path == ADDED_BY_P5 and isinstance(old.get("result"), dict) and "engine_tables" not in old["result"] and was is None and isinstance(now, list)


def record_items(file, old, new, texts, has_c):
    """The differences between the saved records, ledger rows, links and reading of one file."""
    statement = old.get("document_type") in STATEMENTS
    differences = list(walk({key: value for key, value in old.items() if key != "requests"}, {key: value for key, value in new.items() if key != "requests"}))
    rest, items = [], []
    for path, was, now in differences:
        field = ".".join(str(step) for step in path)
        if is_added_by_p5(path, was, now, old):
            items.append(Item("g", file, field, was, now, "P5, G8: the run result's new key, the baseline has none"))
        elif path[:2] == ("result", "header") and statement and not is_header_evidence(path):
            items.append(Item("bstop", file, field, was, now, "an engine-read statement's header value or status: stop and ask the human (R5, U2)"))
        elif statement and (is_header_evidence(path) or is_statement_reference(path, old)):
            items.append(Item("b", file, field, was, now, "evidence / reference only, the recorded value and status equal"))
        elif path[-1] == "notes" and statement and isinstance(was, list) and isinstance(now, list) and gone_grid_row_notes(was, now):
            items.append(Item("d", file, field, was, now, "H6: a grid-row coverage note is gone"))
        else:
            rest.append((path, was, now))
    others = [path for path, _, _ in rest if evidence_prefix(path) is None]
    for path, was, now in rest:
        prefix = evidence_prefix(path)
        if has_c and prefix is not None and not any(other[:len(prefix)] == prefix for other in others):
            ids = named_ids(texts, was, now, tfb.ids_in(at(old, prefix) or {}), tfb.ids_in(at(new, prefix) or {}))
            before = [name for name in ids if name in named_ids(texts, was, tfb.ids_in(at(old, prefix) or {}))]
            after = [name for name in ids if name in named_ids(texts, now, tfb.ids_in(at(new, prefix) or {}))]
            words = {"baseline ids resolve to": {name: texts[name] for name in before}, "new ids resolve to": {name: texts[name] for name in after}}
            items.append(Item("c'", file, ".".join(str(step) for step in path), was, now, "evidence only; the cited value is recorded equal", words))
        else:
            items.append(Item("x", file, ".".join(str(step) for step in path), was, now))
    return items


def compare_file(file, old, new, texts):
    """Every difference of one file, sorted. A file the baseline or the changed code could not record is compared as such."""
    if "raised" in old or "raised" in new:
        return [] if old == new else [Item("e", file, "raised", old.get("raised"), new.get("raised"))]
    items = request_items(file, old["requests"], new["requests"])
    has_c = any(item.category == "c" for item in items)
    items += record_items(file, old, new, texts, has_c)
    for item in items:
        if item.category == "x":
            item.category = "f" if has_c else "e"
    return items


def compare_reading(file, old, new):
    return [Item("e", file, f"reading.{'.'.join(str(step) for step in path)}", was, now) for path, was, now in walk(old["reading"], new["reading"])]


def compare_all(baseline, current):
    """(items of CH-5, items of CH-6), each sorted into a category."""
    before, after = baseline_files(baseline), current["files"]
    assert sorted(before) == sorted(after), "the baseline and the changed code's capture hold different files"
    items = []
    for file in sorted(before):
        if file.removeprefix("named/") in CHANGED_BY_DESIGN:
            items += compare_reading(file, before[file], after[file])
        else:
            items += compare_file(file, before[file], after[file], current["texts"].get(file, {}))
    old_reader = [Item("e", "old reader (CH-6)", ".".join(str(step) for step in path), was, now) for path, was, now in walk(baseline["ch6"], current["old"])]
    return items, old_reader


def report(items, old_reader):
    """Print every category: (a) summed, (g) counted per file, every other pass listed with fixture, field, baseline and new value. Returns the counts per category."""
    counts = Counter(item.category for item in items)
    print()
    print(f"SC-198: {len(items)} differences in CH-5: " + ", ".join(f"({category}) {counts[category]}" for category in ("a", "b", "c", "c'", "d", "g", "e", "f", "bstop")) +
          f"; CH-6 (old reader): {len(old_reader)} differences")
    expected = Counter((item.file.split("/")[1] if item.file.startswith("generated") else "named", re.sub(r"requests\[\d+\] \w+: ", "", item.field))
                       for item in items if item.category == "a")
    for (group, kind), count in sorted(expected.items()):
        print(f"  (a) {group}: {kind}: {count}")
    added = Counter(item.file for item in items if item.category == "g")
    print(f"  (g) added by P5: result.engine_tables on {len(added)} files, {sum(added.values())} differences")
    for file, count in sorted(added.items()):
        print(f"  (g) {file}: {count}")
    for category in ("b", "c", "c'", "d", "e", "f", "bstop"):
        for item in items:
            if item.category == category:
                print("  " + str(item))
    for item in old_reader:
        print("  " + str(item))
    return counts


_CAPTURE = {}


def outcome():
    """The baseline, the changed code's capture and the sorted differences, once per session (the capture takes about 13 minutes)."""
    if not _CAPTURE:
        state, stop = start_model_server()
        try:
            current = capture_current(state)
        finally:
            stop()
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        items, old_reader = compare_all(baseline, current)
        _CAPTURE.update(items=items, old_reader=old_reader, current=current)
    return _CAPTURE


def show(found, capsys):
    """Print the report once, whichever test runs first (pytest's capture is off for it, so `-q` shows it)."""
    if not found.get("shown"):
        found["shown"] = True
        with capsys.disabled():
            report(found["items"], found["old_reader"])


def listing(items):
    return "\n".join(str(item) for item in items)


def test_sc198_step1_the_saved_layouts_and_pdf_version_equal_the_baseline(capsys):
    """FR-208: every fixture and generated file of CH-5, read again, has each page's layout sha256 and PDF_VERSION of the baseline; so have the new fixtures."""
    found = outcome()
    show(found, capsys)
    different = [item for item in found["items"] if item.field.startswith("reading")]
    assert not different, listing(different)
    assert len(found["current"]["files"]) == 7 + 7 + 120 * 4 + 200


def test_sc198_step1_pdf_layout_has_no_diff_against_start_head():
    probe = subprocess.run(["git", "cat-file", "-e", f"{START_HEAD}^{{commit}}"], cwd=ROOT, capture_output=True)
    if probe.returncode != 0:
        pytest.skip("not a Git checkout holding the feature's START_HEAD")
    changed = subprocess.run(["git", "diff", "--quiet", START_HEAD, "--", "src/home_manager/documents/pdf_layout.py"], cwd=ROOT)
    assert changed.returncode == 0, "src/home_manager/documents/pdf_layout.py differs from START_HEAD (FR-208)"


def test_sc198_step2_every_difference_in_a_record_or_request_is_an_expected_one(capsys):
    """(a), (b)'s evidence part, (c), (c'), (d) pass; a header value or status difference, (e) and (f) fail with the fixture, field, baseline and new value."""
    found = outcome()
    show(found, capsys)
    failing = [item for item in found["items"] if item.category in GATE]
    c_files = [item for item in found["items"] if item.category == "c" and item.file in {failure.file for failure in failing}]
    assert not failing, "STOP the plan and ask the human:\n" + listing(failing) + ("\n(c) differences of those files:\n" + listing(c_files) if c_files else "")


def test_sc198_step3_the_old_reader_is_unchanged(capsys):
    """CH-6: `analyze_legacy` rows, tables and issues on every statement fixture and the statement generator's files, `statement_rows.rebuild` on S, the
    `table_readers` eval's summary counts, and PDF import's preview "not a transactions table" entries for S + DAILY equal the baseline."""
    found = outcome()
    show(found, capsys)
    assert not found["old_reader"], listing(found["old_reader"][:20])


# --- The guard sorts as the plan says (a captured pair is edited by hand: nothing is recorded, no model is asked) ------------------------------------------------

def request(schema, lines, grid=("page-1-layout-table-1",), tables=(), sentence=False):
    keys = ["lines"] + (["reported_tables"] if grid or tables else [])
    return {"schema": schema, "lines": list(lines), "grid_tables": list(grid), "reported_tables": list(tables), "content_keys": sorted(keys), "headings_sentence": sentence}


def statement(**changes):
    header = {"closing_balance": {"value": "1,000.00", "status": "proposed", "evidence": [{"line_id": "page-1-layout-line-5", "quote": "1,000.00"}]}}
    base = {"status": "succeeded", "error": None, "document_type": "bank_statement", "publication": {"status": "published"},
            "result": {"header": header, "rows": [{"amount": "0.36", "evidence": [{"line_id": "page-1-layout-line-8", "quote": "0.36"}]}], "notes": ["a note"],
                       "normalized": {"closing_balance_minor": 100000, "locator": {"line_ids": ["page-1-layout-line-5"], "quotes": ["1,000.00"]}}},
            "evidence_links": [{"record_type": "statement", "locator": {"line_ids": ["page-1-layout-line-5"], "quotes": ["1,000.00"]}}],
            "transactions": [["2026-09-18", 36, "x"]], "reading": {"pdf_version": "v", "pages": [{"layout": "abc"}]},
            "requests": [request("Classification", ["l1", "l2"]), request("Transactions", ["l1", "l2"], sentence=False)]}
    base.update(changes)
    return base


def changed(old, path, value):
    new = json.loads(json.dumps(old))
    target = new
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return new


TEXTS = {"page-1-layout-line-5": "Ending Balance 1,000.00", "page-1-layout-line-6": "Closing 1,000.00", "page-1-layout-line-8": "09/18 TEST 0.36"}


def sorted_out(old, new, texts=TEXTS):
    return compare_file("S", old, new, texts)


def stripped(old):
    """The same file as the changed code gives it: the printed grid gone from every request."""
    new = json.loads(json.dumps(old))
    for item in new["requests"]:
        item["grid_tables"], item["content_keys"] = [], ["lines"]
    return new


def test_guard_an_equal_file_has_no_difference_and_the_grid_going_is_expected():
    old = statement()
    assert sorted_out(old, json.loads(json.dumps(old))) == []
    assert {item.category for item in sorted_out(old, stripped(old))} == {"a"}


def test_guard_the_headings_sentence_goes_only_where_no_engine_or_vision_table_is_in_context():
    old = statement(requests=[request("BankStatementSummary", ["l1"], sentence=True)])
    gone = stripped(old)
    gone["requests"][0]["headings_sentence"] = False
    assert {item.category for item in sorted_out(old, gone)} == {"a"}
    kept = stripped(old)
    assert {item.category for item in sorted_out(old, kept)} == {"a", "e"}  # The sentence stays with no table in context: not the letter of (a).
    with_table = json.loads(json.dumps(old))
    with_table["requests"][0]["reported_tables"] = ["page-1-pay-1"]
    new = json.loads(json.dumps(with_table))
    new["requests"][0].update(grid_tables=[], content_keys=["lines", "reported_tables"], headings_sentence=False)
    assert "e" in {item.category for item in sorted_out(with_table, new)}  # A table is in context and the sentence went: not the letter of (a).


def test_guard_a_header_value_or_status_difference_is_a_stop_and_evidence_only_passes():
    old = statement()
    quote = stripped(changed(old, ("result", "header", "closing_balance", "evidence"), [{"line_id": "page-1-layout-line-6", "quote": "Closing 1,000.00"}]))
    assert {item.category for item in sorted_out(old, quote)} == {"a", "b"}
    for field, value in (("value", "1,001.00"), ("status", "needs_review")):
        stop = sorted_out(old, stripped(changed(old, ("result", "header", "closing_balance", field), value)))
        assert [item.category for item in stop if item.category not in ("a",)] == ["bstop"], field


def test_guard_a_difference_in_a_file_with_no_c_difference_is_e_and_in_a_c_file_is_f():
    old = statement()
    value = stripped(changed(old, ("result", "rows"), [{"amount": "0.37", "evidence": [{"line_id": "page-1-layout-line-8", "quote": "0.36"}]}]))
    assert {item.category for item in sorted_out(old, value)} == {"a", "e"}
    cited = stripped(changed(old, ("result", "rows", 0, "evidence"), [{"line_id": "page-1-layout-line-6", "quote": "Closing 1,000.00"}]))
    assert {item.category for item in sorted_out(old, cited)} == {"a", "e"}  # Evidence on a file with no (c) difference is not (c').
    lines = stripped(old)
    lines["requests"][1]["lines"] = ["l1"]
    assert {item.category for item in sorted_out(old, lines)} == {"a", "c"}
    lines_and_value = stripped(changed(old, ("result", "rows"), [{"amount": "0.37", "evidence": []}]))
    lines_and_value["requests"][1]["lines"] = ["l1"]
    assert "f" in {item.category for item in sorted_out(old, lines_and_value)}
    lines_and_status = stripped(changed(old, ("status",), "failed"))
    lines_and_status["requests"][1]["lines"] = ["l1"]
    assert {item.category for item in sorted_out(old, lines_and_status)} == {"a", "c", "f"}


def test_guard_c_is_the_summary_or_rows_request_of_a_grid_carrying_file_and_nothing_else():
    old = statement(requests=[request("Classification", ["l1", "l2"]), request("Transactions", ["l1"]), request("Transactions", ["l2"])])
    fewer = stripped(old)
    fewer["requests"] = fewer["requests"][:2]
    fewer["requests"][1]["lines"] = ["l1", "l2"]
    assert {item.category for item in sorted_out(old, fewer)} == {"a", "c"}
    other = statement(requests=[request("Classification", ["l1"], grid=()), request("Transactions", ["l1"], grid=())])
    other_new = json.loads(json.dumps(other))
    other_new["requests"][1]["lines"] = ["l1", "l2"]
    assert {item.category for item in sorted_out(other, other_new)} == {"e"}  # No grid before: FR-202 explains nothing here.


def test_guard_c_prime_passes_evidence_only_on_a_c_file_and_prints_the_words():
    old = statement()
    new = stripped(changed(old, ("result", "rows", 0, "evidence"), [{"line_id": "page-1-layout-line-6", "quote": "Closing 1,000.00"}]))
    new["requests"][1]["lines"] = ["l1"]
    found = sorted_out(old, new)
    prime = [item for item in found if item.category == "c'"]
    assert {item.category for item in found} == {"a", "c", "c'"} and len(prime) == 2  # The line id and the quote.
    assert prime[0].words["baseline ids resolve to"] == {"page-1-layout-line-8": "09/18 TEST 0.36"}
    assert prime[0].words["new ids resolve to"] == {"page-1-layout-line-6": "Closing 1,000.00"}
    assert "09/18 TEST 0.36" in str(prime[0]) and "Closing 1,000.00" in str(prime[0])
    moved = stripped(changed(old, ("result", "rows", 0), {"amount": "0.37", "evidence": [{"line_id": "page-1-layout-line-6", "quote": "Closing 1,000.00"}]}))
    moved["requests"][1]["lines"] = ["l1"]
    assert "f" in {item.category for item in sorted_out(old, moved)}  # The cited value moved: (c') does not apply to the record.


def test_guard_d_is_only_the_two_grid_row_notes_on_a_statement():
    notes = ["a note", "Several extracted records cite the same native table row; check for duplicate records.", "3 native table row(s) were not accounted for in the extracted fields; review the source tables."]
    old = changed(statement(), ("result", "notes"), notes)
    assert {item.category for item in sorted_out(old, stripped(changed(old, ("result", "notes"), ["a note"])))} == {"a", "d"}
    assert {item.category for item in sorted_out(old, stripped(changed(old, ("result", "notes"), ["a note", notes[1]])))} == {"a", "d"}
    assert {item.category for item in sorted_out(old, stripped(changed(old, ("result", "notes"), [])))} == {"a", "e"}  # A note that is not one of the two.
    receipt = changed(old, ("document_type",), "receipt")
    assert {item.category for item in sorted_out(receipt, stripped(changed(receipt, ("result", "notes"), ["a note"])))} == {"a", "e"}


def test_guard_g_is_only_the_result_top_level_engine_tables_key_and_decides_nothing_else():
    old = statement()
    tables = [{"id": "page-1-layout-table-1", "page": 1, "rows": []}]
    added = stripped(changed(old, ("result", "engine_tables"), tables))
    found = sorted_out(old, added)
    assert {item.category for item in found} == {"a", "g"}
    assert [item.field for item in found if item.category == "g"] == ["result.engine_tables"]
    # The same key nested in the normalized record or the publication is not (g): the file has no (c) difference, so each is (e).
    for path in (("result", "normalized", "engine_tables"), ("publication", "engine_tables"), ("result", "rows", 0, "engine_tables")):
        assert {item.category for item in sorted_out(old, stripped(changed(old, path, tables)))} == {"a", "e"}, path
    # Not a list, or the baseline already had the key: not (g).
    assert {item.category for item in sorted_out(old, stripped(changed(old, ("result", "engine_tables"), "x")))} == {"a", "e"}
    had = changed(old, ("result", "engine_tables"), [])
    assert {item.category for item in sorted_out(had, stripped(changed(had, ("result", "engine_tables"), tables)))} == {"a", "e"}
    # A changed value elsewhere on the same file is sorted as before, beside the (g) item: (e) without a (c) difference, (f) with one.
    other = changed(added, ("result", "rows"), [{"amount": "0.37", "evidence": [{"line_id": "page-1-layout-line-8", "quote": "0.36"}]}])
    assert {item.category for item in sorted_out(old, other)} == {"a", "g", "e"}
    other["requests"][1]["lines"] = ["l1"]
    assert {item.category for item in sorted_out(old, other)} == {"a", "g", "c", "f"}
    # (g) never makes a (c) file's other differences pass: a (c) file with only the key is (a), (c) and (g).
    lines = changed(added, ("result", "engine_tables"), tables)
    lines["requests"][1]["lines"] = ["l1"]
    assert {item.category for item in sorted_out(old, lines)} == {"a", "c", "g"}


def test_guard_a_changed_reading_or_a_reader_difference_is_never_expected():
    old = statement()
    assert {item.category for item in sorted_out(old, stripped(changed(old, ("reading", "pages"), [{"layout": "def"}])))} == {"a", "e"}
    assert [item.field for item in compare_reading("S", old, changed(old, ("reading", "pdf_version"), "w"))] == ["reading.pdf_version"]
