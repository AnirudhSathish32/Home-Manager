"""Saved readings open as they did, and one that cannot be converted is refused (specs/reading-stages: SC-09, SC-10, SC-10-V1, CK-TYPE.6; FR-04, FR-05, FR-06, FR-14, FR-22).

Every saved reading is synthetic (`reading_stages_fixtures.saved_readings`, written straight into a temporary library the way the old code wrote it). The expected
values are the committed characterization of today's behaviour (tests/reading_stages_data, never regenerated): this file only reads it.
"""

import copy
import json
import logging
from pathlib import Path
import re
import subprocess
import tempfile

from fastapi.testclient import TestClient
import pytest

from home_manager.app.api import create_app
from home_manager.documents import page_converters
from home_manager.documents.layout_context import citation_lines, context_tables, evidence_lines, evidence_tables, native_page, saved_lines, viewer_context
from home_manager.documents.pdf_reader import read_result
from home_manager.documents.receipt_service import ReceiptService
from home_manager.library import text_index
from home_manager.library.scanner import ScanLimits
import reading_stages_fixtures as rsf

DATA = Path(__file__).resolve().parent / "reading_stages_data"
AUTH = {"Authorization": "Bearer test-session-token"}
URL = "http://127.0.0.1:8765"
NAMES = ["pdf-pages-v1", "pdf-pages-v2-tables", "pdf-pages-v3-layout", "pdf-pages-v4-indent", "pdf-v4-vision-page", "receipt-images-v1", "receipt-images-v2-tables",
         "receipt-images-v3-indent", "receipt-ocr-v1", "receipt-vision-v4", "receipt-vision-v5-text", "receipt-vision-v6-tables", "receipt-vision-v7-indent"]
_BASES = {}


def golden():
    return json.loads((DATA / "ch4.json").read_text(encoding="utf-8"))["readings"]


def bases(model):
    """Today's own reading of TP-1 and MX-1, the bases of the saved readings whose layout has to match a real file (made once; the writer is not what this slice changes)."""
    base = rsf.baseline()
    for source in ("tp1", "mx1"):
        if source not in _BASES:
            _BASES[source] = base.real_reading(model, source)
    return _BASES


def saved_reading(model, name):
    return copy.deepcopy(rsf.saved_readings(lambda source: bases(model)[source])[name])


def captured(model, saved):
    """The CH-4 capture of one saved reading from the code as it is now: the same items `reading_stages_baseline.saved_case` holds, without the engines' `PageView`."""
    base = rsf.baseline()
    name, writer = base.SOURCES[saved["source"]]
    with base.library() as (store, root):
        path = root / name
        writer(path)
        doc = base.add_document(store, name, path)
        rsf.bind_hash(saved, doc["current_hash"])
        run_id = rsf.install(store, doc, saved)
        service = ReceiptService(store)
        text_index.index_quietly(store, run_id)
        row = service.view(run_id)
        evidence = read_result(saved["result"])
        found = {"get": rsf.strip_run(row), "line_ids": [line["id"] for line in row["result"]["lines"]], "citation_lines": [line.id for line in citation_lines(evidence)],
                 "saved_lines": base.attempt(saved_lines, saved["result"]),
                 "pages": rsf.handoff_pages(evidence) if hasattr(evidence, "pages") else None,
                 "native_page": [native_page(page) for page in evidence.pages] if hasattr(evidence, "pages") else None}
        if hasattr(evidence, "pages"):
            found["viewer_context"] = viewer_context(evidence)
            found["evidence"] = base.evidence_captures(evidence, saved["result"])
        found["search"] = base.attempt(text_index.search, store, saved["word"])
        base.reset(model)
        try:
            extraction, requests = base.record(store, model, service, doc, run_id, base.stub_for_lines(row["result"]["lines"]))
            found["record"] = base.capture_record(store, extraction, requests)
        except Exception as error:  # noqa: BLE001 - what the code does with the reading is the result
            found["record"] = {"raised": f"{type(error).__name__}: {str(error)[:300]}"}
        return rsf.anonymised(found)


def differences(found, expected):
    """Every item of the capture against the committed one (the pages without their `PageView`, which belongs to the engines)."""
    base = rsf.baseline()
    wrong = [key for key, value in found.items() if key != "pages" and base.bounded(value, depth=3) != expected[key]]
    if found["pages"] is not None:
        node = expected["pages"]
        for index, entry in enumerate(found["pages"]):
            wrong += [f"pages[{index}].{key}" for key, value in entry.items() if base.bounded(value, depth=5) != rsf.golden_part(rsf.golden_item(node, index), key)]
    return wrong


@pytest.mark.parametrize("name", NAMES)
def test_sc09_a_saved_reading_opens_searches_and_extracts_as_it_did(local_model, name):
    """SC-09.1 – .3 (the GET body, Text and Tables tabs, saved lines, citation lines, search, extraction) equal CH-4, per loadable version."""
    expected = golden()[name]
    found = captured(local_model, saved_reading(local_model, name))
    assert found["get"]["status"] == "succeeded"
    rsf.check_tax_evidence(found["record"])
    assert differences(found, expected) == []
    assert set(found) - {"viewer_context", "evidence"} == {key for key in expected if key not in ("kind", "version", "viewer_context", "evidence")}


@pytest.mark.parametrize("name", NAMES)
def test_sc09_4_opening_a_saved_reading_writes_nothing(local_model, name):
    """SC-09.4: opening, searching and extracting leave the row's status, result and time and the run folder as they were; no stage record, no raw reply."""
    base = rsf.baseline()
    saved = saved_reading(local_model, name)
    file_name, writer = base.SOURCES[saved["source"]]
    with base.library() as (store, root):
        path = root / file_name
        writer(path)
        doc = base.add_document(store, file_name, path)
        rsf.bind_hash(saved, doc["current_hash"])
        run_id = rsf.install(store, doc, saved)
        service = ReceiptService(store)

        def state():
            with store.connection() as db:
                row = tuple(db.execute("SELECT status,error,result_json,updated_at,options_json,parser_version FROM parse_runs WHERE id=?", (run_id,)).fetchone())
            folder = service.folder(run_id)
            return row, base.listing(folder) if folder.exists() else None

        before = state()
        service.get(run_id)
        service.view(run_id)
        text_index.index_quietly(store, run_id)
        base.reset(local_model)
        base.attempt(base.record, store, local_model, service, doc, run_id, base.stub_for_lines(service.get(run_id)["result"]["lines"]))  # an OCR reading is refused, as today
        assert state() == before
        folder = service.folder(run_id)
        assert not folder.exists() or not [path.name for path in folder.rglob("*") if path.name.startswith(("raw-reply", "stage-record"))]


def test_sc09_7_no_migration_was_added():
    """SC-09.7: no file under src/home_manager/library/migrations/ is new."""
    migrations = Path(page_converters.__file__).resolve().parents[1] / "library" / "migrations"
    try:
        added = subprocess.run(["git", "diff", "--name-only", "--diff-filter=A", "b98b017", "--", str(migrations)], capture_output=True, text=True, check=True, cwd=migrations).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git history is not available")
    assert added.strip() == ""


# --- The shared pages of a saved reading (SC-09.5, .6, .6a) -----------------------------------------------------------------------------------------

def loaded(model, name):
    saved = saved_reading(model, name)
    rsf.bind_hash(saved, "0" * 64)  # a reading with no blob of its own (the OCR reading, TP-NL) is given one to validate
    return saved, read_result(saved["result"])


@pytest.mark.parametrize("name", [name for name in NAMES if name not in ("pdf-pages-v1", "pdf-pages-v2-tables", "pdf-pages-v3-layout", "pdf-pages-v4-indent")])
def test_sc09_5_a_saved_image_reading_is_its_lines_and_tables_with_no_boxes(local_model, name):
    saved, evidence = loaded(local_model, name)
    pages = page_converters.pages_of(evidence)
    sources = evidence.pages if hasattr(evidence, "pages") else [evidence]
    assert len(pages) == len(sources)
    for shared, source in zip(pages, sources):
        if hasattr(evidence, "pages") and source.method == "embedded_text":
            continue  # a text page of a saved PDF reading is the PDF converter's (SC-09.6a)
        assert [(line.id, line.text) for line in shared.lines] == [(line.id, line.text) for line in source.lines]
        assert shared.pieces == [] and shared.layout_lines == [] and shared.blocks == [] and shared.coordinate_system is None
        assert shared.eligibility == "no_positions"
        assert [grid.id for grid in shared.tables] == [table.id for table in (source.vision_tables.tables if source.vision_tables else [])]
        if source.vision_tables and source.vision_tables.tables:
            assert {grid.origin for grid in shared.tables} == {page_converters.GRID_ORIGINS[source.vision_tables.origin]}
        assert shared.source.producer == page_converters.SAVED_IMAGE_CONVERTER and shared.source.producer_version == page_converters.SAVED_IMAGE_CONVERTER_VERSION
        assert shared.source.saved_version == evidence.parser_version


def test_sc09_6_the_ocr_reading_converts_from_its_saved_lines_alone(local_model):
    saved, evidence = loaded(local_model, "receipt-ocr-v1")
    assert evidence.blocks, "the OCR reading has blocks with boxes: the converter must not read them"
    [shared] = page_converters.pages_of(evidence)
    assert shared.source.reader == "ocr" and shared.eligibility == "no_positions" and shared.pieces == []
    dumped = json.dumps(shared.model_dump())
    assert "polygon" not in dumped and "confidence" not in dumped
    assert [line.id for line in shared.lines] == [line.id for line in evidence.lines]


@pytest.mark.parametrize("name", ["pdf-pages-v1", "pdf-pages-v2-tables"])
def test_sc09_6a_saved_text_pages_without_a_layout_come_from_the_pdf_converter(local_model, name):
    """SC-09.6a (FR-02, N5): lines and ids as saved, no piece or box, verdict no_positions, tables tagged by their loaded origin."""
    saved, evidence = loaded(local_model, name)
    pages = page_converters.pages_of(evidence)
    origins = []
    for shared, source in zip(pages, evidence.pages):
        assert source.layout is None and native_page(source) is False
        assert shared.source.producer == page_converters.PDF_CONVERTER and shared.source.producer_version == page_converters.PDF_CONVERTER_VERSION
        assert [(line.id, line.text) for line in shared.lines] == [(line.id, line.text) for line in source.lines]
        assert shared.pieces == [] and shared.coordinate_system is None and shared.eligibility == "no_positions"
        assert [grid.id for grid in shared.tables] == [table.id for table in (source.vision_tables.tables if source.vision_tables else [])]
        origins += [(grid.origin, source.vision_tables.origin) for grid in shared.tables]
    assert ("text_separators", "text_separators") in origins
    if name == "pdf-pages-v2-tables":
        assert ("vision_model", "reported") in origins
    # The pipe-rebuilt table reaches the handoff's tables as today and never the viewer's (only a printed grid is shown there).
    assert [table.id for table in evidence_tables(evidence)] == [table.id for page in evidence.pages for table in (page.vision_tables.tables if page.vision_tables else [])]
    assert [table.id for table in context_tables(evidence)] == [table.id for table in evidence_tables(evidence)]
    assert viewer_context(evidence)["tables"] == []
    assert [line.id for line in evidence_lines(evidence)] == [line.id for page in evidence.pages for line in page.lines]


# --- CK-TYPE.6: the handoff built from the shared page equals today's, page by page ---------------------------------------------------------------------

@pytest.mark.parametrize("kind", rsf.PIN_GENERATORS)
def test_ck_type_6_the_handoff_from_the_shared_page_is_byte_equal_to_the_characterization(kind):
    """`project_page`, `evidence_lines`, `evidence_tables`, `context_tables`, `viewer_context`, `saved_lines` and `citation_lines` for every page of a case of each generator."""
    base = rsf.baseline()
    golden_cases = base.read_gzip(DATA / "ch1" / f"{kind}.json.gz")["cases"]
    for index in (0, 3):
        with tempfile.TemporaryDirectory(prefix="hm-handoff-") as temporary:
            case = base.GENERATORS[kind].layout(index)
            result, payload = base.read_only(temporary, case.pages)
        assert rsf.handoff_differences(result, payload, golden_cases[f"case{index}"]["read"]) == [], (kind, index)


# --- SC-10: a saved reading that cannot be converted -------------------------------------------------------------------------------------------------

def corrupted_pdf(model, secret):
    """A saved pdf-pages-v4-indent reading that still validates as a `PDFResult` but the PDF converter cannot convert: a layout issue code no reader ever wrote."""
    saved = saved_reading(model, "pdf-v4-vision-page")
    page = saved["result"]["pages"][0]
    assert page["method"] == "embedded_text" and page["layout"]
    page["lines"][0]["text"] = f"{secret} " + page["lines"][0]["text"]
    page["layout"]["issues"] = ["zqx_unknown_issue"]
    page["layout"]["coverage"] = "needs_review"
    read_result(saved["result"])  # still a valid reading
    return saved


def corrupted_image(model, secret):
    """A saved receipt-vision-v7-indent reading that validates as a `ReceiptResult` but the saved-image converter cannot convert: a version string no writer ever saved (a saved table is validated against its lines on load, so no table can be saved that the grid then refuses)."""
    saved = saved_reading(model, "receipt-vision-v7-indent")
    body = saved["result"]
    body["lines"][0]["text"] = f"{secret} " + body["lines"][0]["text"]
    body["model_text"] = body["extracted_text"] = "\n".join(line["text"] for line in body["lines"])

    body["parser_version"] = "receipt-vision-v99-unknown"  # a version no writer ever saved: a `ReceiptResult` keeps any string, the converter reads only the known ones
    read_result(body)
    return saved


class Library:
    """A library behind the real API with saved readings written straight into it."""

    def __init__(self, root):
        self.base = rsf.baseline()
        self.root = root
        self.app = create_app(root / "control", "test-session-token", limits=ScanLimits(stability_seconds=0))
        self.client = TestClient(self.app, base_url=URL)
        self.client.__enter__()
        self.app.state.manager.configure(str(root / "managed"))
        self.store = self.app.state.manager.store
        self.service = ReceiptService(self.store)

    def add(self, saved):
        name, writer = self.base.SOURCES[saved["source"]]
        path = self.root / name
        writer(path)
        document = self.base.add_document(self.store, name, path)
        rsf.bind_hash(saved, document["current_hash"])
        return document, rsf.install(self.store, document, saved)

    def row(self, run_id):
        with self.store.connection() as db:
            return tuple(db.execute("SELECT status,error,result_json,updated_at,options_json,parser_version FROM parse_runs WHERE id=?", (run_id,)).fetchone())

    def close(self):
        self.client.__exit__(None, None, None)


def check_unconvertible(model, caplog, tmp_path, corrupted, healthy_name, secret, converter, version):
    """SC-10 / SC-10-V1 checkpoints 1 – 5 for one unconvertible reading beside one that converts."""
    library = Library(tmp_path)
    try:
        caplog.set_level(logging.DEBUG)
        bad_doc, bad = library.add(corrupted)
        good_doc, good = library.add(saved_reading(model, healthy_name))
        before = library.row(bad)
        assert secret in before[2]
        # 1. Extract: the run fails naming the reading and the stage, with none of its text.
        library.base.reset(model)
        extraction, requests = library.base.record(library.store, model, library.service, bad_doc, bad, library.base.stub_for_lines([{"id": "line-1", "text": "x"}]))
        assert extraction["status"] == "failed"
        assert bad in extraction["error"] and "converter" in extraction["error"] and secret not in extraction["error"]
        assert requests == []
        # 2. GET: a 400 with the detail only.
        response = library.client.get(f"/api/receipt-runs/{bad}", headers=AUTH)
        assert response.status_code == 400
        body = response.json()
        assert list(body) == ["detail"] and "can't be shown" in body["detail"] and "converter" in body["detail"] and bad in body["detail"]
        assert secret not in response.text
        # `get` is not the route: it does not raise, and leaves out only the viewer's context.
        row = library.service.get(bad)
        assert row["status"] == "succeeded" and "layout_context" not in row["result"]
        # 3. History lists it with its row as before.
        history = {entry["id"]: entry for entry in library.service.history(bad_doc["id"])}
        assert history[bad]["status"] == "succeeded" and history[bad]["parser_version"] == corrupted["version"] and history[bad]["error"] is None
        # 4. The other reading opens as its CH-4 golden, and searches and extracts.
        ok = library.client.get(f"/api/receipt-runs/{good}", headers=AUTH)
        assert ok.status_code == 200
        assert library.base.bounded(rsf.strip_run(ok.json()), depth=3) == golden()[healthy_name]["get"]
        text_index.index_quietly(library.store, good)
        assert library.base.attempt(text_index.search, library.store, golden_word(healthy_name))["documents"]
        library.base.reset(model)
        recorded, _ = library.base.record(library.store, model, library.service, good_doc, good, library.base.stub_for_lines(library.service.get(good)["result"]["lines"]))
        expected_run = rsf.golden_part(golden()[healthy_name]["record"], "run")
        assert recorded["status"] == rsf.golden_part(expected_run, "status")
        # 5. The log names the run, the stage, the converter and its version, and no text of the reading.
        assert secret not in caplog.text
        named = [record.getMessage() for record in caplog.records if bad in record.getMessage() and "converter" in record.getMessage()]
        assert any(f"converter={converter}" in message and f"version={version}" in message for message in named)
        # Nothing was rewritten.
        assert library.row(bad) == before
        folder = library.service.folder(bad)
        assert not folder.exists() or not any(folder.rglob("*"))
    finally:
        library.close()


def golden_word(name):
    return {"pdf-pages-v4-indent": "SYNTH"}.get(name, "Coffee")


def test_sc10_a_pdf_reading_the_converter_cannot_convert_is_refused_naming_the_stage(local_model, caplog, tmp_path):
    secret = "ZQX-SECRET-A"
    check_unconvertible(local_model, caplog, tmp_path, corrupted_pdf(local_model, secret), "pdf-pages-v4-indent", secret,
                        page_converters.PDF_CONVERTER, page_converters.PDF_CONVERTER_VERSION)


def test_sc10_v1_an_image_reading_the_saved_image_converter_cannot_convert_is_refused_naming_the_stage(local_model, caplog, tmp_path):
    secret = "ZQX-SECRET-C"
    corrupted = corrupted_image(local_model, secret)
    corrupted["source"] = "group"  # a document of its own beside the healthy reading's
    check_unconvertible(local_model, caplog, tmp_path, corrupted, "receipt-vision-v7-indent", secret,
                        page_converters.SAVED_IMAGE_CONVERTER, page_converters.SAVED_IMAGE_CONVERTER_VERSION)


def test_the_message_names_the_reading_and_the_stage_and_holds_no_text(caplog):
    error = page_converters.ConversionError(page_converters.PDF_CONVERTER, page_converters.PDF_CONVERTER_VERSION)
    with caplog.at_level(logging.WARNING):
        refusal = page_converters.reading_unavailable("run123", error)
    assert isinstance(refusal, ValueError)
    assert str(refusal) == "This reading can't be shown: stage converter failed for reading run123."
    assert re.search(r"run=run123 stage=converter converter=pdf-converter version=pdf-converter-1", caplog.text)


# --- Review round 1, R2: the handoff and the legacy reasoning path read the shared page --------------------------------------------------------------------

def test_r2_the_handoff_lines_of_an_image_reading_the_converter_refuses_are_not_passed_on(local_model):
    reading = read_result(corrupted_image(local_model, "ZQX-SECRET-R2")["result"])
    for call in (evidence_lines, citation_lines, context_tables):
        with pytest.raises(page_converters.ConversionError):
            call(reading)


def test_r2_the_legacy_reasoning_path_refuses_an_unconvertible_image_reading_before_asking_the_model(local_model, caplog, tmp_path):
    from home_manager.documents.reasoning import ReasoningConfig, ReasoningService, interpret

    secret = "ZQX-SECRET-R2B"
    corrupted = corrupted_image(local_model, secret)
    corrupted["source"] = "group"
    config = ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning")
    with pytest.raises(page_converters.ConversionError):
        interpret(config, read_result(corrupted["result"]))
    assert local_model["requests"] == []
    library = Library(tmp_path)
    try:
        caplog.set_level(logging.DEBUG)
        document, run_id = library.add(corrupted)
        service = ReasoningService(library.store, library.service)
        reasoning_id, created = service.enqueue(document["id"], run_id, config)
        service.run(reasoning_id)
        row = service.get(reasoning_id)
        assert created and row["status"] == "failed" and row["result"] is None
        assert row["error"] == f"This reading can't be shown: stage converter failed for reading {run_id}."
        assert local_model["requests"] == []
        assert secret not in caplog.text and secret not in json.dumps(row, default=str)
        assert any(f"run={run_id} stage=converter" in record.getMessage() for record in caplog.records)
    finally:
        library.close()
