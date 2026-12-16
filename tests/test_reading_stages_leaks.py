"""Raw replies never leak (specs/reading-stages: SC-16, FR-18; the markers of the contract's Conventions).

Two kinds of marker, so a leak can be searched for without confusing it with the reading's own text:
- the reply-only marker `ZQX-RAW-<case>`: in the reply's bytes, never in the reading (a failed attempt's whole reply; in a valid reply, a duplicate leading `"lines"` key shadowed by the
  real one). It may appear only in the kept raw-reply file of the attempt that carried it, when that attempt is the one kept.
- the line marker `ZQX-LINE-<case>`: the first line text of a valid reply, so the reading's own text. It is where today's reading text is (`result.json`, `parse_runs.result_json`, the `GET`
  lines, search, the reasoning handoff) and never in a log line, `parse_runs.error`, `model_runs`, a status or progress message, or the stage record.

Each of SC-02, SC-03, SC-04, SC-05 (1 - 3) and SC-15 runs in its own library through the real app (`create_app` and a `TestClient`), with every log record captured at DEBUG and every request
body the model double was sent. `chunked_model` delivers R-HUGE and R-EDGE (SC-05.2 - .3), `local_model` every other reply (Amendment 2026-12-05 (E1)).
"""

import ast
import contextlib
import json
import logging
from pathlib import Path
import re
import tempfile

from fastapi.testclient import TestClient
import pytest

from home_manager.app.api import create_app
from home_manager.core.jobs import Work
from home_manager.documents import reading_stages
from home_manager.library import text_index
from home_manager.library.scanner import ScanLimits
from reading_format_fixtures import INPUT_FILES
import reading_stages_fixtures as rsf
from test_reading_stages import RECORD, REPLIES, record_fault, reply_fault

SRC = Path(__file__).resolve().parents[1] / "src" / "home_manager"
STATIC = SRC / "app" / "static"
RAW_MARKERS = ("ZQX-RAW-PH1", "ZQX-RAW-BAD", "ZQX-RAW-RESCUE")
LINE = "ZQX-LINE-PH1"
MAIN, RESCUE = "raw-reply-page-1-main.txt", "raw-reply-page-1-rescue.txt"
BAD_BAD = "Model output did not contain valid full text after a text-only retry."


@pytest.fixture
def base():
    return rsf.baseline()


@pytest.fixture
def chunked():
    with rsf.chunked_model() as state:
        yield state


@contextlib.contextmanager
def app_library(base):
    """A library behind the real app: (TestClient, Manager, the folder holding the library and the control folder)."""
    with tempfile.TemporaryDirectory(prefix="hm-reading-stages-") as temporary:
        root = Path(temporary)
        app = create_app(root / "control", "test-session-token", limits=ScanLimits(stability_seconds=0))
        with TestClient(app, base_url=base.URL) as client:
            manager = app.state.manager
            manager.configure(str(root / "managed"))
            yield client, manager, root


def database_text(store):
    """Every row of every table, as text, and each parse run's and model run's columns apart."""
    with store.connection() as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        everything = {}
        for table in tables:
            try:
                everything[table] = repr([tuple(row) for row in db.execute(f'SELECT * FROM "{table}"')])
            except Exception:  # noqa: BLE001 - a virtual table that cannot be read whole holds nothing the others do not
                continue
    return everything


def files_holding(root, marker):
    """The files under `root` whose bytes hold `marker`, by path relative to `root`."""
    needle = marker.encode("utf-8")
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file() and needle in path.read_bytes())


def log_text(caplog):
    formatter = logging.Formatter()
    return "\n".join(formatter.format(record) + " " + repr(record.args) for record in caplog.records)


def read_it(base, manager, model, name, source, raw, work):
    base.reset(model)
    model["raw_outputs"] = list(raw)
    doc = base.add_document(manager.store, name, source)
    service = manager.receipts
    run_id, created = service.enqueue(doc["id"], vision=model["config"])
    assert created
    service.run(run_id, work)
    return doc, run_id


def check_leaks(base, client, manager, root, model, doc, run_id, work, caplog, kept, published, record_it=True):
    """The checkpoints of SC-16 for one reading. `kept`: {reply file name: [reply-only markers it holds]}, the only places a reply-only marker may be."""
    store, service = manager.store, manager.receipts
    folder = service.folder(run_id)
    extra = {}
    # 1. Read; GET the run; list History; for a published reading, Record.
    auth = {"Authorization": "Bearer test-session-token"}
    bodies = [client.get(f"/api/receipt-runs/{run_id}", headers=auth), client.get(f"/api/documents/{doc['id']}/receipt-runs", headers=auth)]
    row = service.get(run_id)
    requests = []
    if published and record_it:
        extraction, requests = base.record(store, model, service, doc, run_id, rsf.ph1_reasoning_stub())
        assert extraction["status"] == "succeeded", extraction["status"]
        bodies.append(client.get(f"/api/receipts/{doc['id']}/extractions", headers=auth))
        extra["extraction"] = json.dumps(extraction, default=str)
    assert [response.status_code for response in bodies] == [200] * len(bodies)
    # 2. The reply-only markers: only inside the kept file of the attempt that carried them.
    for marker in RAW_MARKERS:
        expected = sorted(f"managed/extracted/{run_id}/{name}" for name, markers in kept.items() if marker in markers)
        found = [path for path in files_holding(root, marker) if not path.endswith((".db", ".db-wal", ".db-shm"))]
        assert found == expected, marker
        tables = database_text(store)
        assert not [table for table, text in tables.items() if marker in text], f"{marker} is in the database"
        assert marker not in log_text(caplog), f"{marker} is in a log record"
        assert marker not in json.dumps(model["requests"], default=str), f"{marker} was sent to the model"
        assert not [response for response in bodies if marker in response.text], f"{marker} is in an API response"
        assert marker not in json.dumps([row["error"], row["status"], str(work.status), str(work.progress)]), f"{marker} is in a status or error"
        assert marker not in json.dumps(row["model_runs"], default=str) and marker not in json.dumps(extra), marker
        assert marker not in "".join(path.read_text(encoding="utf-8") for path in folder.glob("stage-record.json")), f"{marker} is in the stage record"
    # The kept reply is exactly the reply, byte for byte, and the markers inside it are the ones the case says.
    for name in kept:
        assert (folder / name).is_file(), name
    assert sorted(path.name for path in folder.glob("raw-reply-*")) == sorted(kept)
    # 3. The line marker: where today's reading text is; never in a log, an error, a status, model_runs or the stage record.
    assert LINE not in log_text(caplog) and LINE not in json.dumps([row["error"], str(work.status), str(work.progress)]) and LINE not in json.dumps(row["model_runs"], default=str)
    assert not [path for path in folder.glob("stage-record.json") if LINE in path.read_text(encoding="utf-8")]
    if published:
        assert LINE in (folder / "result.json").read_text(encoding="utf-8") and LINE in json.dumps(row["result"])
        assert [line["text"] for line in row["result"]["lines"]][0] == LINE and LINE in bodies[0].text
        hits = text_index.search(store, "ZQX LINE PH1")["documents"]
        assert any(LINE in passage["text"] for document in hits for passage in document["passages"]), "search shows the reading's own text"
        if requests:
            assert LINE in json.dumps(requests), "the reasoning handoff carries the reading's text"
        assert reading_stages.record(store, run_id) is not None or "record" not in kept
    else:
        assert row["result"] is None and not [name for name in tables if "ZQX-" in tables[name]], "a run that publishes nothing leaves no marker in any table"
        assert not files_holding(folder, "ZQX-")
    # The kept files are where the contract says, and the reading's own text is not in the record (C-NOTEXT).
    assert marker_free_record(store, run_id)


def marker_free_record(store, run_id):
    found = reading_stages.record(store, run_id)
    return found is None or ("ZQX-" not in json.dumps(found) and not [text for text in rsf.PH1_TEXTS if text in json.dumps(found)])


def scenario(base, model, caplog, raw, kept, published, faults=None, record_it=True, name="ph1.png"):
    caplog.set_level(logging.DEBUG)
    with app_library(base) as (client, manager, root):
        work = Work.detached()
        if faults:
            faults()
        doc, run_id = read_it(base, manager, model, name, INPUT_FILES["receipt.png"], raw, work)
        row = manager.receipts.get(run_id)
        assert (row["status"] == "succeeded") == published, (row["status"], row["error"])
        if not published:
            assert row["error"] == BAD_BAD
        check_leaks(base, client, manager, root, model, doc, run_id, work, caplog, kept, published, record_it)
        return run_id


def test_sc16_sc02_a_first_try_reading_keeps_its_reply_only_in_its_file(base, local_model, caplog):
    scenario(base, local_model, caplog, [REPLIES["R-MAIN"]], {MAIN: ["ZQX-RAW-PH1"]}, True)


def test_sc16_sc03_the_failed_attempts_reply_is_nowhere_and_the_rescue_reply_only_in_its_file(base, local_model, caplog):
    scenario(base, local_model, caplog, [REPLIES["R-BAD"], REPLIES["R-RESCUE"]], {RESCUE: ["ZQX-RAW-RESCUE"]}, True)
    assert [request["response_format"]["json_schema"]["name"] for request in local_model["requests"][:2]] == ["document_transcription", "document_text_fallback"]


def test_sc16_sc04_a_reading_that_publishes_nothing_leaves_no_marker_anywhere(base, local_model, caplog):
    scenario(base, local_model, caplog, [REPLIES["R-BAD"], REPLIES["R-BAD"]], {}, False)


def test_sc16_sc05_1_a_reply_that_cannot_be_written_is_nowhere(base, local_model, caplog, monkeypatch):
    scenario(base, local_model, caplog, [REPLIES["R-MAIN"]], {}, True, faults=lambda: reply_fault(monkeypatch))


def test_sc16_sc05_2_a_reply_over_1_mib_is_nowhere_and_never_in_a_request_body(base, chunked, caplog):
    scenario(base, chunked, caplog, [REPLIES["R-HUGE"]], {}, True, record_it=False)
    assert chunked["requests"] and "ZQX-RAW-" not in json.dumps(chunked["requests"])


def test_sc16_sc05_3_a_reply_of_exactly_1_mib_is_only_in_its_file(base, chunked, caplog):
    scenario(base, chunked, caplog, [REPLIES["R-EDGE"]], {MAIN: ["ZQX-RAW-PH1"]}, True, record_it=False)
    assert chunked["requests"] and "ZQX-RAW-" not in json.dumps(chunked["requests"])


def test_sc16_sc15_a_record_that_cannot_be_written_leaves_the_reply_only_in_its_file(base, local_model, caplog, monkeypatch):
    run_id = scenario(base, local_model, caplog, [REPLIES["R-MAIN"]], {MAIN: ["ZQX-RAW-PH1"]}, True, faults=lambda: record_fault(monkeypatch))
    assert run_id and RECORD not in log_text(caplog), "the log names the run and the error type, not a file or a text"


def test_sc16_the_check_sees_a_marker_where_it_should_not_be(base, local_model, caplog):
    """The scan finds a reply-only marker in a log line, in the database and in a second file, so a pass above means something."""
    caplog.set_level(logging.DEBUG)
    with app_library(base) as (client, manager, root):
        doc, run_id = read_it(base, manager, local_model, "ph1.png", INPUT_FILES["receipt.png"], [REPLIES["R-MAIN"]], Work.detached())
        extracted = manager.receipts.folder(run_id)
        assert files_holding(root, "ZQX-RAW-PH1") != []
        (extracted / "leak.txt").write_text("ZQX-RAW-PH1", encoding="utf-8")
        assert sorted(path for path in files_holding(root, "ZQX-RAW-PH1") if path.endswith(".txt")) == [f"managed/extracted/{run_id}/leak.txt", f"managed/extracted/{run_id}/{MAIN}"]
        logging.getLogger("home_manager.test").warning("a leak ZQX-RAW-PH1")
        assert "ZQX-RAW-PH1" in log_text(caplog)
        with manager.store.connection() as db:
            db.execute("UPDATE parse_runs SET error=? WHERE id=?", ("ZQX-RAW-PH1", run_id))
        assert [table for table, text in database_text(manager.store).items() if "ZQX-RAW-PH1" in text and table == "parse_runs"] == ["parse_runs"]


# --- SC-16.4: static ------------------------------------------------------------------------------------------------------------------------------------------------

def test_sc16_4_no_page_script_or_style_refers_to_the_reply_files_or_the_functions_that_read_them():
    pattern = re.compile(r"raw-reply|stage-record|stage_record|raw_replies|reading_stages")
    assert [path.relative_to(STATIC).as_posix() for path in STATIC.rglob("*") if path.is_file() and pattern.search(path.read_text(encoding="utf-8", errors="ignore"))] == []


def test_sc16_4_no_module_outside_the_stages_module_reads_a_reply_or_the_record():
    found = []
    for path in sorted(SRC.rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        if relative == "documents/reading_stages.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
            if name == "raw_replies" or (isinstance(node, ast.Attribute) and node.attr == "record" and ast.unparse(node.value) == "reading_stages"):
                found.append((relative, node.lineno, ast.unparse(node)))
            elif isinstance(node, ast.ImportFrom) and node.module and node.module.endswith("reading_stages"):
                found += [(relative, node.lineno, alias.name) for alias in node.names if alias.name in ("raw_replies", "record")]
    assert found == []


def test_sc16_4_inside_the_stages_module_a_reply_is_read_only_by_the_read_function():
    tree = ast.parse((SRC / "documents" / "reading_stages.py").read_text(encoding="utf-8"))
    functions = {node.name: node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    reading = {name for name, node in functions.items() if any(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in ("read_bytes", "read_text", "open")
                                                              for call in ast.walk(node))}
    assert reading == {"write_record", "record", "raw_replies", "read_reply_file"}
    [reader] = [call for call in ast.walk(functions["raw_replies"]) if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "read_bytes"]
    assert ast.unparse(reader.func) == "path.read_bytes", "the one read of a reply file"
    [donated] = [call for call in ast.walk(functions["read_reply_file"]) if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "read_bytes"]
    assert ast.unparse(donated.func) == "path.read_bytes", "the one read of a donated reply file"
