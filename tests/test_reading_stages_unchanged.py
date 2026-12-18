"""Nothing changes for documents read today (specs/reading-stages: SC-14, CK-API).

The expected values are the committed characterization of the code before the feature (tests/reading_stages_data, never regenerated); this file reads the same
things from the code as it is and compares. This slice's part: the handoff, viewer and search items of SC-14.1 (`-k handoff`) and the API's (`-k api`). The
engines' and finance layers' items belong to the slice that moves them, and the photo and PDF readings of the later slices add theirs here.
"""

import ast
import contextlib
import json
from pathlib import Path
import tempfile

import pytest

from home_manager.documents.pdf_reader import read_result
import reading_stages_fixtures as rsf

DATA = Path(__file__).resolve().parent / "reading_stages_data"
SAMPLE = 10  # every tenth case of each generator, and its first: the cases of one generator differ in layout, not in kind
REACHED = {"statement": 200, "bill": 120, "paystub": 120, "receipt": 120, "investment": 120}


def generator_cases(kind):
    return list(range(0, REACHED[kind], SAMPLE))


@pytest.mark.parametrize("kind", rsf.PIN_GENERATORS)
def test_handoff_items_of_every_sampled_generator_case_equal_the_characterization(kind):
    """SC-14.1: `native_page`, `project_page`, `evidence_*`, `context_tables`, `citation_lines`, `viewer_context` and `saved_lines` of a text PDF read now equal CH-1's."""
    base = rsf.baseline()
    cases = base.read_gzip(DATA / "ch1" / f"{kind}.json.gz")["cases"]
    wrong = {}
    for index in generator_cases(kind):
        with tempfile.TemporaryDirectory(prefix="hm-handoff-") as temporary:
            result, payload = base.read_only(temporary, base.GENERATORS[kind].layout(index).pages)
        differences = rsf.handoff_differences(result, payload, cases[f"case{index}"]["read"])
        if differences:
            wrong[index] = differences
    assert wrong == {}


SPECIAL = {"TP-U-OVL": ("write_tp_u_ovl", None, None), "TP-U-UNI": ("write_tp1", (("unicode_mapping",), {}), None), "TP-U-DEG": ("write_tp1", (("degenerate_glyph",), {}), None),
           "TP-V": ("write_tp_v", None, None), "MX-1": ("write_mx1", None, "mx1")}


@pytest.mark.parametrize("name", sorted(SPECIAL))
def test_handoff_items_of_the_untrusted_the_model_table_and_the_mixed_pdfs_equal_the_characterization(local_model, name):
    """TP-U ×3 (an untrusted layout), TP-V (a layout with no table beside model tables) and MX-1 (a text page and a scanned one): `native_page` stays false where it was."""
    base = rsf.baseline()
    writer, injection, raw = SPECIAL[name]
    expected = base.read_gzip(DATA / "ch1" / "special.json.gz")["cases"][name]["read"]

    def read_now(injection):
        with base.library() as (store, root):
            source = root / f"{name.lower()}.pdf"
            getattr(rsf, writer)(source)
            doc = base.add_document(store, source.name, source)
            with (rsf.injected_issue(*injection[0], **injection[1]) if injection else contextlib.nullcontext()):
                run_id, service = base.read(store, local_model, doc, raw=[rsf.mx1_reply()] if raw else None)
            assert service.get(run_id)["status"] == "succeeded"
            return base.stored_result(service, run_id)

    result, payload = read_now(injection)
    if name == "TP-V" and (result.pages[0].layout.tables or not result.pages[0].vision_tables):
        result, payload = read_now((("pdf_table_ambiguous",), {"plain_tables": True}))  # the plan's alternative: a layout that finds a table has it emptied
    assert rsf.handoff_differences(result, payload, expected) == []
    if name != "MX-1":
        assert rsf.handoff_pages(result)[0]["native_page"] is False


def test_handoff_items_of_the_synthetic_eval_pdfs_equal_the_characterization():
    base = rsf.baseline()
    expected = base.read_gzip(DATA / "ch1" / "evals_synthetic.json.gz")["cases"]["cases"]
    with tempfile.TemporaryDirectory(prefix="hm-handoff-") as temporary:
        root = Path(temporary)
        cases = base.synthetic_pdf_cases(root / "corpus")
        assert {name for name, _, _ in cases} == set(expected)
        for name, path, _ in cases:
            folder = root / name
            folder.mkdir()
            result, payload = base.read_only(folder, source=path)
            assert rsf.handoff_differences(result, payload, expected[name]) == [], name


# --- The API (CK-API.1, .2) ---------------------------------------------------------------------------------------------------------------------------

def test_api_ck_api_1_and_2_the_responses_equal_the_characterization_and_show_no_stages(local_model):
    """`GET /api/receipt-runs/{id}` for a reading of each kind, the history of each document, Settings and an unknown run: byte-equal to CH-5 (stripped); no key
    names a stage or a raw reply."""
    base = rsf.baseline()
    expected = json.loads((DATA / "ch5.json").read_text(encoding="utf-8"))
    found = base.plain(base.ch5(local_model))
    assert found["runs"].keys() == expected["runs"].keys()
    for kind in expected["runs"]:
        assert found["runs"][kind] == expected["runs"][kind], kind
        assert found["history"][kind] == expected["history"][kind], kind
    assert found["settings"] == expected["settings"] and found["unknown_run"] == expected["unknown_run"]

    def keys(value):
        if isinstance(value, dict):
            return {str(key) for key in value} | {name for item in value.values() for name in keys(item)}
        return {name for item in value for name in keys(item)} if isinstance(value, list) else set()

    names = set().union(*(keys(item["body"]) for kind in found["runs"] for item in (found["runs"][kind], found["history"][kind]) if item["status"] == 200))
    assert not [name for name in names if "stage" in name.lower() or "raw_reply" in name.lower() or "raw-reply" in name.lower()]


def test_api_the_view_of_every_loadable_saved_reading_is_what_get_returns(local_model):
    """`view` (the API's read) is `get` for every reading that converts (FR-15: the response is unchanged)."""
    base = rsf.baseline()
    bases = {source: base.real_reading(local_model, source) for source in ("tp1", "mx1")}
    for name, saved in rsf.saved_readings(lambda source: bases[source]).items():
        with base.library() as (store, root):
            file_name, writer = base.SOURCES[saved["source"]]
            writer(root / file_name)
            doc = base.add_document(store, file_name, root / file_name)
            rsf.bind_hash(saved, doc["current_hash"])
            run_id = rsf.install(store, doc, saved)
            service = base.ReceiptService(store)
            assert json.dumps(service.view(run_id), sort_keys=True) == json.dumps(service.get(run_id), sort_keys=True), name
            assert read_result(saved["result"]) is not None


# --- SL-04: the engines, the finance layers and extraction read shared pages (SC-14.1 for the PDF items, SC-14.2, SC-01.1 - .2, SC-01-V1, CK-STATIC.1a(iii)) ------------------------------

RECORDED = 20  # every twentieth case of each generator goes through the whole Record (the reasoning requests, rows and ledger); every case's read is compared above


def read_special(base, local_model, name):
    """TP-U ×3, TP-V and MX-1 read through the real service: (the PDFResult, the JSON it was loaded from), as the characterization read them."""
    writer, injection, raw = SPECIAL[name]
    with base.library() as (store, root):
        source = root / f"{name.lower()}.pdf"
        getattr(rsf, writer)(source)
        doc = base.add_document(store, source.name, source)
        with (rsf.injected_issue(*injection[0], **injection[1]) if injection else contextlib.nullcontext()):
            run_id, service = base.read(store, local_model, doc, raw=[rsf.mx1_reply()] if raw else None)
        assert service.get(run_id)["status"] == "succeeded"
        return base.stored_result(service, run_id)


@pytest.mark.parametrize("kind", rsf.PIN_GENERATORS)
def test_pdf_reads_of_every_sampled_generator_case_equal_the_characterization(kind):
    """SC-14.1, CK-STATIC.1a(iii): the saved result, every page's `PageView` (rows, baselines, boxes, `size`), the handoff and viewer reads, the five engines' rows and the seven
    finance layers' readings of a text PDF read now equal CH-1's. Sampled here (every tenth case and the first); a one-off run compared all of them (the slice's handoff)."""
    base = rsf.baseline()
    cases = base.read_gzip(DATA / "ch1" / f"{kind}.json.gz")["cases"]
    wrong = {}
    for index in generator_cases(kind):
        case = base.GENERATORS[kind].layout(index)
        currency, statement_type = base.arguments(kind, case)
        with tempfile.TemporaryDirectory(prefix="hm-pdf-") as temporary:
            result, payload = base.read_only(temporary, case.pages)
        differences = rsf.pdf_differences(result, payload, cases[f"case{index}"]["read"], currency, statement_type)
        if differences:
            wrong[index] = differences
    assert wrong == {}


@pytest.mark.parametrize("kind", rsf.PIN_GENERATORS)
def test_pdf_pageview_of_every_page_of_the_sampled_cases_equals_the_view_of_its_layout(kind):
    """CK-STATIC.1a(iii): for every page, the view built from the converter's shared page has CH-1's rows (word ids), per-word baselines and boxes, `size`, row baselines and line map."""
    base = rsf.baseline()
    cases = base.read_gzip(DATA / "ch1" / f"{kind}.json.gz")["cases"]
    wrong = []
    for index in generator_cases(kind)[::2]:
        with tempfile.TemporaryDirectory(prefix="hm-pageview-") as temporary:
            result, _ = base.read_only(temporary, base.GENERATORS[kind].layout(index).pages)
        golden = cases[f"case{index}"]["read"]["pages"]
        for position, page in enumerate(result.pages):
            expected = rsf.golden_part(rsf.golden_item(golden, position), "page_view")
            if base.bounded(rsf.shared_page_view(page), depth=5) != expected:
                wrong.append((index, page.number))
    assert wrong == []


@pytest.mark.parametrize("name", sorted(SPECIAL))
def test_pdf_reads_of_the_untrusted_the_model_table_and_the_mixed_pdfs_equal_the_characterization(local_model, name):
    """SC-01-V1 (C-SAME parts): TP-U ×3, TP-V and MX-1's text page keep their `result_json`, line ids, viewer context and every item the engines and finance layers read. (CH-1 holds no
    Record for these files, so there is no reasoning payload to compare.)"""
    base = rsf.baseline()
    expected = base.read_gzip(DATA / "ch1" / "special.json.gz")["cases"][name]["read"]
    result, payload = read_special(base, local_model, name)
    if name == "TP-V" and (result.pages[0].layout.tables or not result.pages[0].vision_tables):
        raise AssertionError("TP-V: the file read now has a layout table; the characterization's injection double applies")
    assert rsf.pdf_differences(result, payload, expected) == []


def test_pdf_reads_of_the_synthetic_eval_pdfs_equal_the_characterization():
    base = rsf.baseline()
    expected = base.read_gzip(DATA / "ch1" / "evals_synthetic.json.gz")["cases"]["cases"]
    with tempfile.TemporaryDirectory(prefix="hm-pdf-evals-") as temporary:
        root = Path(temporary)
        for name, path, statement_type in base.synthetic_pdf_cases(root / "corpus"):
            folder = root / name
            folder.mkdir()
            result, payload = base.read_only(folder, source=path)
            assert rsf.pdf_differences(result, payload, expected[name], "USD", statement_type) == [], name


@pytest.mark.parametrize("kind", rsf.PIN_GENERATORS)
def test_pdf_record_of_the_sampled_generator_cases_equals_the_characterization(local_model, kind):
    """SC-01.2: a text PDF recorded with the stub reasoning gives CH-1's reasoning requests, evidence links, ledger rows and run: every twentieth case of each generator."""
    base = rsf.baseline()
    cases = base.read_gzip(DATA / "ch1" / f"{kind}.json.gz")["cases"]
    wrong = {}
    for index in range(0, REACHED[kind], RECORDED):
        differences = rsf.record_differences(local_model, kind, index, cases[f"case{index}"]["record"])
        if differences:
            wrong[index] = differences
    assert wrong == {}


def test_pdf_tp1_read_and_recorded_through_the_service_equal_case_zero_of_the_characterization(local_model):
    """SC-01.1 - .2 (C-SAME): TP-1 (case 0 of the statement generator) read by the service: `result_json`, line ids, `viewer_context` and `saved_lines` equal CH-1's, and the Record's
    reasoning payload, engine rows and recorded fields equal CH-1's. The version constants are unchanged (SC-01.2: CH-6)."""
    base = rsf.baseline()
    golden = base.read_gzip(DATA / "ch1" / "statement.json.gz")["cases"]["case0"]
    with base.library() as (store, root):
        source = root / "tp1.pdf"
        rsf.write_tp1(source)
        doc = base.add_document(store, source.name, source)
        run_id, service = base.read(store, local_model, doc)
        assert service.get(run_id)["status"] == "succeeded"
        result, payload = base.stored_result(service, run_id)
    # The characterization read the file with the reader alone; the service saves the same `result.json` plus the top-level `lines` it joins from the pages.
    saved = {key: value for key, value in payload.items() if key != "lines"}
    assert [line["id"] for line in payload["lines"]] == [line["id"] for page in payload["pages"] for line in page["lines"]]
    assert rsf.pdf_differences(result, saved, golden["read"]) == []
    assert rsf.handoff_differences(result, payload, golden["read"]) == []
    assert rsf.record_differences(local_model, "statement", 0, golden["record"]) == []


def test_versions_the_five_saved_version_constants_equal_the_characterization():
    """SC-14.2 (CH-6): `PDF_VERSION`, `GROUP_VERSION`, `VISION_VERSION`, `REASONING_VERSION` and `EXTRACTION_VERSION` are what they were."""
    expected = json.loads((DATA / "ch6.json").read_text(encoding="utf-8"))
    now = rsf.baseline().ch6()
    assert {name: expected[name] for name in now} == now


# --- SL-05: the image reader reads through the format parsers (SC-14.1 for CH-2, SC-03-P through the reader) ------------------------------------------------------------------------

def first_difference(now, golden, path=""):
    """The first path where two JSON values differ, with both values cut short ('' when equal)."""
    if now == golden:
        return ""
    if isinstance(now, dict) and isinstance(golden, dict):
        for key in sorted({*now, *golden}):
            found = first_difference(now.get(key), golden.get(key), f"{path}/{key}")
            if found:
                return found
    if isinstance(now, list) and isinstance(golden, list) and len(now) == len(golden):
        for index, (left, right) in enumerate(zip(now, golden)):
            found = first_difference(left, right, f"{path}/{index}")
            if found:
                return found
    return f"{path}: {json.dumps(now)[:120]} != {json.dumps(golden)[:120]}"


def test_photo_ch2_every_image_eval_case_reads_and_records_as_it_did(local_model):
    """SC-14.1: each of CH-2's image cases (the synthetic eval images and the receipt-layout cases) read with its committed v7-lines stub and recorded: the stripped run row, line ids,
    issue codes, regions, vision requests and the Record. Every case, none sampled."""
    base = rsf.baseline()
    expected = json.loads((DATA / "ch2.json").read_text(encoding="utf-8"))["cases"]
    with tempfile.TemporaryDirectory(prefix="hm-ch2-") as temporary:
        root = Path(temporary)
        cases = [*base.synthetic_image_cases(root / "synthetic"), *base.receipt_layout_cases(root)]
        assert sorted(name for name, *_ in cases) == sorted(expected)
        wrong = {}
        for name, lines, indents, path in cases:
            stub = base.v7_answer(lines, indents)
            assert stub == json.loads((DATA / "ch2_stubs" / f"{name}.json").read_text(encoding="utf-8")), f"{name}: the committed stub differs"
            case = json.loads(json.dumps(base.plain(base.ch2_image_case(local_model, name, path, stub))))
            rsf.check_tax_evidence(case["record"])
            found = first_difference(case, expected[name])
            if found:
                wrong[name] = found
    assert wrong == {}


def test_photo_ch2_the_three_reading_format_captures_and_the_rescue_cases_read_as_they_did(local_model, tmp_path):
    """SC-14.1: the image, scanned-PDF and group captures of tests/reading_format_data equal the committed v7_* files, and CH-2-RS-IMG, -SCAN and -GRP (an invalid first reply,
    then a document_text_fallback reply) each make the two-request sequence for their rescued page and read as they did."""
    base = rsf.baseline()
    expected = json.loads((DATA / "ch2.json").read_text(encoding="utf-8"))
    found, equal = base.ch2_format_inputs(local_model, tmp_path)
    assert equal == {"image": True, "pdf": True, "group": True}
    assert first_difference(json.loads(json.dumps(base.plain(found))), expected["format_inputs"]) == ""
    for name, kind in (("CH-2-RS-IMAGE", "image"), ("CH-2-RS-SCAN", "scan"), ("CH-2-RS-GROUP", "group")):
        got = json.loads(json.dumps(base.plain(base.rescue_case(local_model, kind))))
        assert first_difference(got, expected["rescue"][name]) == "", name
        schemas = base.request_schemas(got)
        assert schemas == (["document_transcription", "document_text_fallback"] if kind != "group" else ["document_transcription", "document_transcription", "document_text_fallback"])


def test_photo_the_reader_builds_from_every_parser_row_reply_what_it_built_before(local_model):
    """SC-03-P through the app's reader: `transcribe`, an image reading (`transcribe_preview`) and a scanned PDF (`complete_pdf`) read each row's replies in call order to the
    lines, tables and issue codes parsers.json holds."""
    base = rsf.baseline()
    expected = json.loads((DATA / "parsers.json").read_text(encoding="utf-8"))["rows"]
    wrong = {}
    for row_id, fmt, raw in base.parser_rows(rsf.sp1()["answer"]):
        found = first_difference(json.loads(json.dumps(base.plain(base.parser_row(local_model, row_id, fmt, raw)))), expected[row_id])
        if found:
            wrong[row_id] = found
    assert wrong == {}


# --- SL-06: the record and the replies are shown nowhere (CK-API.3, .4) ----------------------------------------------------------------------------------------------------

APP = Path(__file__).resolve().parent.parent / "src" / "home_manager" / "app"
# CK-API.3 (FR-15, OD-1): the record's and the replies' file names, `RECORD_FILE` and the read function `raw_replies` appear nowhere under `app/`; `app/static/` does not even name the module.
FILE_NAMES = ("raw-reply", "stage-record", "raw_replies", "RECORD_FILE")
READ_NAMES = {"raw_replies", "RECORD_FILE", "OWN_FILE"}
# The one use of the module from `app/` (FR-24, OD-9): (file, expression) -> why. Each is found exactly once, so a stale entry fails like the allowlist of tests/test_table_finder_sites.py.
SWEEP_ALLOWED = {
    ("manager.py", "from ..documents import reading_stages"): "the import of the module whose sweep `open_library` calls",
    ("manager.py", "reading_stages.sweep("): "the library-open sweep, right after the `recover()` loop (FR-24, OD-9)",
}


def uses_of_the_stages_module(path):
    """Every way the Python file at `path` could reach the record, the replies or the module: [(expression, why it is not allowed)] for what is not just an English word `record`."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    attributes = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "reading_stages"}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            module = getattr(node, "module", None) or ""
            if "reading_stages" in module or any("reading_stages" in alias.name for alias in node.names):
                found.append(ast.unparse(node))  # includes `from ..documents.reading_stages import record` and any `as` rename
            found.extend(f"{alias.name} imported" for alias in node.names if alias.name in READ_NAMES)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "reading_stages":
            found.append(f"reading_stages.{node.attr}" + ("(" if id(node) in called else ""))
        elif isinstance(node, ast.Name) and node.id == "reading_stages" and id(node) not in attributes:
            found.append("reading_stages (used as a value)")
        elif isinstance(node, ast.Name) and node.id in READ_NAMES:
            found.append(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in READ_NAMES:
            found.append(ast.unparse(node))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and any(name in node.value for name in (*FILE_NAMES, "reading_stages")):
            found.append(f"the string {node.value!r}")
    return found


def test_api_ck_api_3_nothing_under_app_names_the_record_the_replies_or_the_function_that_reads_them():
    """`app/static/` names neither file, the module nor the read functions; `app/` Python names neither file, `RECORD_FILE`, `raw_replies` or `reading_stages.record`, and uses the module only as the allowed sweep.

    The Python is read as a syntax tree, so the English word "record" (a ledger record, a local called `record`) is not a hit: only a reference reached through `reading_stages`, an import from it or one
    of the names that exist only there. The text of every `app/` file (comments too) is still checked for the two file names.
    """
    static = APP / "static"
    hits = [f"static/{path.relative_to(static)}: {name}" for path in static.rglob("*") if path.is_file()
            for name in (*FILE_NAMES, "reading_stages") if name.encode() in path.read_bytes()]
    hits += [f"{path.relative_to(APP)}: {name}" for path in APP.rglob("*.py") if "__pycache__" not in path.parts and "static" not in path.parts
             for name in FILE_NAMES if name in path.read_text(encoding="utf-8")]
    used = sorted((path.relative_to(APP).as_posix(), expression) for path in APP.rglob("*.py") if "__pycache__" not in path.parts and "static" not in path.parts
                  for expression in uses_of_the_stages_module(path))
    assert hits == []
    assert used == sorted(SWEEP_ALLOWED), "only the FR-24 sweep may use the module from app/, once each: " + repr(used)


def test_api_ck_api_4_the_read_function_returns_the_record_and_the_reply_of_a_photo_and_none_for_an_earlier_run(local_model):
    from home_manager.documents import reading_stages
    base = rsf.baseline()
    main = rsf.replies()["R-MAIN"]
    with base.library() as (store, root):
        doc = base.add_document(store, "ph1.png", rsf.INPUT_FILES["receipt.png"])
        run_id, service = base.read(store, local_model, doc, raw=[main])
        found = reading_stages.record(store, run_id)
        assert found["run_id"] == run_id and found["pages"][0]["path"] == "photo"
        assert reading_stages.raw_replies(store, run_id) == [{"page": 1, "region": None, "attempt": "main", "status": "kept", "bytes": main.encode("utf-8")}]
        for path in service.folder(run_id).iterdir():  # a run made before the feature: neither file
            if reading_stages.OWN_FILE.fullmatch(path.name):
                path.unlink()
        assert reading_stages.record(store, run_id) is None and reading_stages.raw_replies(store, run_id) == []


# --- SL-06: the run folder now also holds the feature's own files ------------------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def without_the_stage_files(monkeypatch):
    """The characterization's run-folder listings (CH-2, CH-3) were taken before the feature wrote a raw reply and a stage record beside `result.json`. A listing here leaves those two
    kinds of file out; test_reading_stages.py asserts them, name by name, against CH-3's listing plus exactly the new files (C-FOLDER). No assertion of this file is changed."""
    from home_manager.documents import reading_stages
    base = rsf.baseline()
    real = base.listing

    def listing(folder):
        return {name: size for name, size in real(folder).items() if "/" in name or not reading_stages.OWN_FILE.fullmatch(name)}

    monkeypatch.setattr(base, "listing", listing)
