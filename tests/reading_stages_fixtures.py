"""Synthetic fixtures of specs/reading-stages (test-contract.md "Fixtures", plan P11): the inputs, the stub replies, the markers, the saved readings
of every loadable version, the issue-injection double and the list of stripped fields.

Used by tests/reading_stages_baseline.py (run once at b98b017, before any `src/` change of the feature) and by the later slices' tests. Nothing here
reads application behaviour: every value is built from the committed inputs (tests/reading_format_data/inputs), the generators and drawn pictures, so a
test compares today's captures with what changed code does with the same input. Synthetic data only: nothing under the user's library or the donated corpus.

Placeholders the contract fixes: PH-1 (`receipt.png` with replies R-MAIN, R-BAD, R-RESCUE, R-HUGE, R-EDGE), TP-1 (case 0 of the statement generator),
TP-U-OVL (real overlapping draws), TP-U-UNI and TP-U-DEG (the issue-injection double), TP-V (a real pipe-table PDF), TP-NL (saved text pages without a layout),
MX-1 (a mixed PDF), SC3-PDF (three scanned pages), RG-1 (two receipts in one photo), GR-1 (two images read as one document), PH-2 (a second photo), SP-1
(a spans page with boxes). The raw replies carry the contract's markers (FR-18).
"""

import contextlib
import copy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
import json
import pathlib
import re
import socket
import threading

from PIL import Image, ImageDraw

from dining_receipt_fixtures import BREAKFAST_INDENTS, BREAKFAST_TEXTS, breakfast_stub
from evals import receipt_layouts
from home_manager.documents import format_parsers, page_converters
from home_manager.documents.receipt_service import ReceiptService
from home_manager.models import residency
from home_manager.models.vision import VisionConfig
from model_server import ModelServer, spans_answer
from reading_format_fixtures import INPUT_FILES, INPUT_HASHES, mask_port
import table_engine_generator as statement_gen
from receipt_review_fixtures import check_unconfirmed_receipts
from test_pdf import STATEMENT, make_pdf
from test_regions import receipt as draw_paper

CONTROL = "tests/reading_format_data"

# --- Markers (FR-18) ----------------------------------------------------------------------------------------------------------------------------------------


def line_marker(case):
    """The first line text of a valid stub reply: the reading's own text, so it is where today's same text is."""
    return f"ZQX-LINE-{case}"


def raw_marker(case):
    """Text that is in the reply bytes but never in the reading: a failed attempt's reply, or a duplicate leading "lines" key shadowed by the real one."""
    return f"ZQX-RAW-{case}"


# --- chunked_model (contract Doubles, Amendment 2026-12-05 (E1)) -------------------------------------------------------------------------------------------------

CHUNK_CHARACTERS = 8_000


def chunks_of(reply, size=CHUNK_CHARACTERS):
    """`reply` split on character boundaries into consecutive chunks of at most `size` characters (an empty reply is one empty chunk)."""
    return [reply[start:start + size] for start in range(0, len(reply), size)] or [""]


def start_chunked_model():
    """(state, stop) for a loopback stub that serves each reply as several SSE content-delta events, `stop` on the last only, then `[DONE]`.

    `tests/model_server.py` sends a reply as one SSE line and the client refuses any line over 65,536 bytes, so a reply over about 64 KiB (R-HUGE, R-EDGE) cannot pass
    it. This double is used ONLY for R-HUGE, R-EDGE and CH-3's R-MAIN neutrality premise. Otherwise it answers as `local_model` does: the same `models` and
    `model_meta` (so the same model identity), every request body in `state["requests"]`, a `config` on its own loopback port, replies from `state["raw_outputs"]`
    in call order (else `json.dumps(state["output"])`), `finish_reason` from `state["finish_reason"]` on the last chunk."""
    state = {"requests": [], "finish_reason": "stop", "status": 200,
             "models": ["synthetic-vision", "synthetic-reasoning", "test-reasoning", "reasoner"],
             "model_meta": {"size": 4_000_000_000, "n_params": 9_000_000_000},
             "output": {"lines": [], "tables": []}}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            super().setup()

        def respond(self, status, body, content_type):
            head = f"HTTP/1.0 {status} {HTTPStatus(status).phrase}\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\n\r\n"
            try:
                self.wfile.write(head.encode("latin-1") + body)  # one write, as model_server does (docs/development.md "Windows loopback resets")
            except OSError:
                pass

        def do_GET(self):
            if self.path != "/v1/models":
                self.respond(404, b"", "application/json")
                return
            self.respond(200, json.dumps({"object": "list", "data": [
                {"id": model, "object": "model", "owned_by": "synthetic", "created": 0, "meta": state["model_meta"]}
                for model in state["models"]]}).encode(), "application/json")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append(body)
            state["path"] = self.path
            state["headers"] = dict(self.headers)
            raw = state["raw_outputs"].pop(0) if state.get("raw_outputs") else json.dumps(state["output"])
            pieces = chunks_of(raw)
            events = [{"choices": [{"finish_reason": state["finish_reason"] if number == len(pieces) else None, "delta": {"content": piece}}]}
                      for number, piece in enumerate(pieces, 1)]
            stream = "".join("data: " + json.dumps(event) + "\n\n" for event in events) + "data: [DONE]\n\n"
            self.respond(state["status"], stream.encode(), "text/event-stream")

    residency._unsupported.clear()
    residency.configure(True)
    server = ModelServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state["config"] = VisionConfig(base_url=f"http://127.0.0.1:{server.server_port}/v1", model="synthetic-vision")

    def stop():
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    return state, stop


@contextlib.contextmanager
def chunked_model():
    """The `chunked_model` double for a `with` block (a pytest fixture in a test file can wrap it); its server is stopped on exit."""
    state, stop = start_chunked_model()
    try:
        yield state
    finally:
        stop()


# --- Stripped fields (spec "Nondeterministic outputs"; plan P11) -----------------------------------------------------------------------------------------------

# `model_identity` is a fingerprint of the model server's metadata, which includes its port: it differs on every run and is stripped like the port itself.
STRIPPED_KEYS = ("run_id", "parse_run_id", "extraction_run_id", "created_at", "updated_at", "recorded_at", "model_identity")
# A model_runs row: its own id, its timing and its token counts. Each is stripped only where today's payload contains it.
MODEL_RUN_STRIPPED = ("id", "started_at", "finished_at", "time_to_first_token_ms", "prompt_tokens", "completion_tokens", "prompt_eval_ms", "generation_ms", "total_ms",
                      "prompt_tokens_per_second", "generation_tokens_per_second")  # the model_runs columns of migration 010 that time or count a request
RUN_ROW_STRIPPED = ("id",)  # a parse_runs / extraction_runs row's own uuid
HEX_ID = re.compile(r"\b[a-f0-9]{32}\b")


def stripped(value):
    """`value` without any nondeterministic field: the keys of STRIPPED_KEYS and every `*_at` timestamp, the model server's port in every string
    (`mask_port`). A line, row or cell `id` is a stable evidence id and stays; a run's own `id` is dropped by `strip_run`."""
    if isinstance(value, dict):
        return {key: stripped(item) for key, item in value.items() if key not in STRIPPED_KEYS and not (isinstance(key, str) and key.endswith("_at"))}
    if isinstance(value, list):
        return [stripped(item) for item in value]
    if isinstance(value, str):
        return mask_port(value)
    return value


def strip_run(row):
    """A parse_runs or extraction_runs row (as `ReceiptService.get` / `ExtractionService.get` returns it) without its uuid, timestamps, port and model-run telemetry."""
    row = {key: item for key, item in row.items() if key not in RUN_ROW_STRIPPED}
    if "model_runs" in row:
        row["model_runs"] = [{key: item for key, item in run.items() if key not in MODEL_RUN_STRIPPED} for run in row["model_runs"]]
    return anonymised(stripped(row))


def anonymised(value, seen=None):
    """`value` with every 32-hex run or document id replaced by `<id-N>` in order of first appearance (a source_key or locator that embeds one)."""
    seen = {} if seen is None else seen
    if isinstance(value, dict):
        return {key: anonymised(item, seen) for key, item in value.items()}
    if isinstance(value, list):
        return [anonymised(item, seen) for item in value]
    if isinstance(value, str):
        return HEX_ID.sub(lambda match: seen.setdefault(match.group(0), f"<id-{len(seen) + 1}>"), value)
    return value


# --- PH-1 and its replies (R-MAIN, R-BAD, R-RESCUE, R-HUGE, R-EDGE) ----------------------------------------------------------------------------------------------

PH1_TEXTS = [line_marker("PH1"), *BREAKFAST_TEXTS[1:]]
PH1_INDENTS = list(BREAKFAST_INDENTS)
BAD_REPLY = '{"lines": [{"text": "' + raw_marker("BAD")  # truncated JSON: "R-BAD"
BAD_PLAIN = '{"lines": [{"text": "'  # the same shape without a marker (CH-2-RS-*: "R-BAD shape, no marker")
HUGE_BYTES, EDGE_BYTES = 1_048_577, 1_048_576


def shadow(marker):
    """A leading "lines" key holding `marker`, shadowed by the real "lines" key that follows (`json.loads` keeps the last)."""
    return '"lines": ' + json.dumps([{"text": marker, "indent": 0}])


def main_reply(case, texts=None, indents=None, tables=None):
    """R-MAIN: the v7-lines main shape `{"lines": [...], "tables": [...]}` of `texts`, with a shadowed `"lines": [ZQX-RAW-<case>]` key before the real one."""
    texts = PH1_TEXTS if texts is None else texts
    indents = PH1_INDENTS if indents is None else indents
    real = json.dumps([{"text": text, "indent": indent} for text, indent in zip(texts, indents)])
    return "{" + shadow(raw_marker(case)) + ', "lines": ' + real + ', "tables": ' + json.dumps([] if tables is None else tables) + "}"


def rescue_reply(texts=None, indents=None):
    """R-RESCUE: the document_text_fallback shape `{"lines": [...]}` with its own shadowed ZQX-RAW-RESCUE key."""
    texts = PH1_TEXTS if texts is None else texts
    indents = PH1_INDENTS if indents is None else indents
    real = json.dumps([{"text": text, "indent": indent} for text, indent in zip(texts, indents)])
    return "{" + shadow(raw_marker("RESCUE")) + ', "lines": ' + real + "}"


def ph1_reasoning_stub():
    """The reasoning replies of Record for PH-1 by schema: the breakfast receipt's stub B0 (tests/dining_receipt_fixtures.py) with its first line's text (the merchant, which
    the replies quote) the marker `ZQX-LINE-PH1`, so every citation matches the reading's own lines."""
    replies = breakfast_stub("B0")[2]
    return json.loads(json.dumps(replies).replace(json.dumps(BREAKFAST_TEXTS[0])[1:-1], PH1_TEXTS[0]))


def padded(reply, size):
    """`reply` with insignificant JSON whitespace inserted after the first `{` so its UTF-8 length is exactly `size`."""
    extra = size - len(reply.encode("utf-8"))
    assert extra >= 0, "the reply is already longer than the size asked for"
    return reply[0] + " " * extra + reply[1:]


def replies():
    """The raw reply strings of PH-1, by name."""
    main = main_reply("PH1")
    return {"R-MAIN": main, "R-BAD": BAD_REPLY, "R-RESCUE": rescue_reply(), "R-HUGE": padded(main, HUGE_BYTES), "R-EDGE": padded(main, EDGE_BYTES)}


# --- The other cases' replies (MX-1, SC3-PDF, RG-1, GR-1, PH-2) ------------------------------------------------------------------------------------------------

def valid_reply(case, rows):
    """A valid main-shape reply of two or three lines for a case: `ZQX-LINE-<case>` first, then `rows`; shadowed `ZQX-RAW-<case>` key before the real one."""
    texts = [line_marker(case), *rows]
    return main_reply(case, texts, [0] * len(texts))


TABLE_BAD = {"header_rows": [{"line_index": 0, "cells": ["Description", "Amount"]}], "rows": [{"line_index": 99, "cells": ["Coffee", "3.00"]}]}


def table_bad_reply():
    """SC-03-V1: the main reply is valid JSON of the right keys but its `tables` cite a line that does not exist: today `table_issue` only, no rescue."""
    return main_reply("PH1", tables=[TABLE_BAD])


def mx1_reply():
    return valid_reply("MX1", ["Scanned note 12.00"])


def sc3_replies():
    """Pages 1 and 2 valid, then R-BAD for main and for rescue of page 3 (SC-04-V1's scanned PDF)."""
    return [valid_reply("SC3-P1", ["Row one 1.00"]), valid_reply("SC3-P2", ["Row two 2.00"]), BAD_REPLY, BAD_REPLY]


def rg1_replies():
    """Two receipts in one photo: one reply per region in call order."""
    return [valid_reply("RG1-A", ["Item A 1.00", "Total 1.00"]), valid_reply("RG1-B", ["Item B 2.00", "Total 2.00"])]


def gr1_replies():
    """Two images read as one document: one reply per page."""
    return [valid_reply("GR1-P1", ["Item 1.00"]), valid_reply("GR1-P2", ["Total 1.00"])]


def ph2_reply(texts, indents):
    return main_reply("PH2", texts, indents)


# --- PDF inputs ---------------------------------------------------------------------------------------------------------------------------------------------

PIPE_PAGE = "Itemised statement\nDescription | Amount\nCoffee beans | 14.50\nFilter papers | 3.20"  # TP-V: layout finds no table, embedded_tables does
NOTE_PAGE = "Quarterly summary\nOpening 1,000.00\nClosing 1,250.00"


def write_tp1(path):
    """TP-1: case 0 of the statement generator, one embedded_text page with a native table."""
    make_pdf(path, statement_gen.layout(0).pages)
    return path


def write_tp_u_ovl(path):
    """TP-U-OVL: TP-1's statement items drawn twice, so the layout carries `overlapping_text` (the tests/test_pdf_layout.py precedent)."""
    items = statement_gen.layout(0).pages[0]["items"]
    make_pdf(path, [{"items": items + items}])
    return path


def write_tp_v(path):
    """TP-V: a real one-page PDF whose text prints a pipe-separated table with recognisable headings: `vision_tables` yes, layout tables none."""
    make_pdf(path, [PIPE_PAGE])
    return path


def write_tp_nl(path):
    """TP-NL's source document: two text pages (the saved readings of it carry no layout; the PDF only gives the document a blob)."""
    make_pdf(path, [PIPE_PAGE, NOTE_PAGE])
    return path


def write_mx1(path):
    """MX-1: page 1 text, page 2 image-only (`vision_model`)."""
    make_pdf(path, [STATEMENT, None])
    return path


def write_sc3(path):
    """SC3-PDF: three scanned pages."""
    make_pdf(path, [None, None, None])
    return path


@contextlib.contextmanager
def injected_issue(code, *, plain_tables=False):
    """The issue-injection double (plan P11, TP-U-UNI, TP-U-DEG): `ReceiptService.child` is wrapped so that, after the real PDF child has written
    `pages.json`, page 1's layout gets exactly `code` among its `issues` and `coverage` becomes `needs_review`. Everything after the child (`complete_pdf`,
    conversion, publish, Record) is the real code. `plain_tables` also turns the layout's table blocks into `paragraph` blocks and empties `tables`
    (still a valid layout), for a TP-V whose layout would find a table."""
    real = ReceiptService.child

    def child(module, source, folder, rotation, env, work, timeout):
        real(module, source, folder, rotation, env, work, timeout)
        if module.endswith("pdf_reader"):
            path = folder / "pages.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            layout = manifest[0]["layout"]
            if code not in layout["issues"]:
                layout["issues"].append(code)
            layout["coverage"] = "needs_review"
            if plain_tables:
                for block in layout["blocks"]:
                    if block["kind"] == "table":
                        block["kind"], block["table_id"] = "paragraph", None
                layout["tables"] = []
            path.write_text(json.dumps(manifest), encoding="utf-8")

    ReceiptService.child = staticmethod(child)
    try:
        yield
    finally:
        ReceiptService.child = staticmethod(real)


# --- Image inputs -------------------------------------------------------------------------------------------------------------------------------------------

def write_rg1(path):
    """RG-1: two receipts on a dark background (the tests/test_regions.py `receipt` helper at two lefts); `find_regions` returns two pieces."""
    image = Image.new("RGB", (1700, 1800), (35, 35, 40))
    draw = ImageDraw.Draw(image)
    for left in (100, 900):
        draw_paper(draw, left, 150 + left // 10, 600, 1400)
    image.save(path, optimize=False, compress_level=9)
    return path


def ph2_receipt():
    """PH-2: a second synthetic receipt (evals/receipt_layouts.py), as (receipt, image, boxes)."""
    receipt = receipt_layouts.make(*receipt_layouts.CASES[0])  # grocery/clean/0: `find_regions` finds one piece of paper
    image, boxes = receipt_layouts.draw(receipt)
    return receipt, image, boxes


def write_ph2(path):
    """PH-2: its image (PNG) and its reply texts (the printed rows, one line each, with its own markers on the first line)."""
    receipt, image, boxes = ph2_receipt()
    image.convert("RGB").save(path, optimize=False, compress_level=9)
    answered = receipt_layouts.answers(receipt, boxes, image.size)["rows"]
    texts = [" ".join(cell["text"] for cell in row["cells"]) for row in answered]
    return [line_marker("PH2"), *texts[1:]], [row["indent"] for row in answered]


def sp1():
    """SP-1: one receipt (evals/receipt_layouts.py `draw`), the spans answer a perfect reading gives for its boxes, and its known rows."""
    receipt = receipt_layouts.make("dining", "clean", 0)
    image, boxes = receipt_layouts.draw(receipt)
    known = receipt_layouts.answers(receipt, boxes, image.size)
    spans = [(cell["text"], cell["box"], cell["handwritten"]) for row in known["rows"] for cell in row["cells"]]
    return {"image": image, "boxes": boxes, "answer": spans_answer(spans), "known": known}


# --- Saved readings (SC-09, plan P11 `ch4`): one per loadable version -------------------------------------------------------------------------------------------

OCR_LINES = ("Gacha's Breakfast Bar", "Coffee $14.95", "Total: $52.76")


def _ocr_reading(blob_hash):
    """`receipt-ocr-v1`: OCR blocks with boxes and lines, no model text (a reading the application stopped writing)."""
    blocks = [{"id": f"block-{number}", "text": text, "confidence": 0.97, "polygon": [[40, 40 + number * 60], [600, 40 + number * 60], [600, 80 + number * 60], [40, 80 + number * 60]]}
              for number, text in enumerate(OCR_LINES, 1)]
    lines = [{"id": f"line-{number}", "text": text, "block_ids": [f"block-{number}"]} for number, text in enumerate(OCR_LINES, 1)]
    text = "\n".join(OCR_LINES)
    return {"schema_version": 1, "parser_version": "receipt-ocr-v1", "transcription_method": "ocr", "title": None, "folder": None, "model_text": None,
            "input_hash": blob_hash, "image_format": "PNG", "original_width": 900, "original_height": 1100, "width": 900, "height": 1100, "exif_orientation": None,
            "clockwise_rotation": 0, "coordinate_space": "oriented_preview_pixels", "engine": {"engine": "synthetic-ocr"}, "model_hashes": {"detector": "0" * 64},
            "blocks": blocks, "lines": lines, "ocr_text": text, "codes": [], "extracted_text": text, "fields": None, "issues": []}


def _without_indent(lines):
    return [{key: item for key, item in line.items() if key != "indent"} for line in lines]


def _vision_tables_of(lines):
    """A table claimed by the model over `lines` (the 'Description | Amount' shape), as `validate_tables` writes it."""
    from home_manager.documents.vision_tables import validate_tables
    ids = [line["id"] for line in lines]
    prefix = ids[0].rsplit("line-", 1)[0]
    from home_manager.documents.receipt_schema import TextLine
    raw = [{"header_rows": [{"line_index": 1, "cells": ["Description", "Amount"]}], "rows": [{"line_index": 2, "cells": ["Coffee beans", "14.50"]}, {"line_index": 3, "cells": ["Filter papers", "3.20"]}]}]
    return validate_tables(raw, [TextLine(id=line["id"], text=line["text"], block_ids=[]) for line in lines], prefix=prefix).model_dump()


def _text_page(number, texts, vision=None):
    lines = [{"id": f"page-{number}-line-{index}", "text": text, "block_ids": []} for index, text in enumerate(texts, 1)]
    return {"number": number, "method": "embedded_text", "lines": lines, **({"vision_tables": vision} if vision is not None else {})}


def saved_readings(real):
    """The thirteen saved readings of SC-09, `{name: SavedReading dict}`, each `{"name", "version", "kind", "source", "word", "result"}`.

    `real(source)` returns the result JSON (a dict) of a real reading today's code made of a source document, for the readings whose saved geometry has to match a real
    file (a layout's source hash): "tp1" (TP-1's PDF, for pdf-pages-v3-layout and -v4-indent) and "mx1" (MX-1, for an image page inside a PDFResult). The others are
    built from the shapes the version table of the plan gives (git history of each version constant) over the committed v7 captures, never from a changed-code run.
    Sources: tp1, tpnl, receipt (receipt.png), group (page1.png + page2.png), mx1."""
    result = {}

    def add(name, version, kind, source, word, body):
        result[name] = {"name": name, "version": version, "kind": kind, "source": source, "word": word, "result": body}

    from reading_format_fixtures import CAPTURES

    def capture(kind):
        return json.loads(CAPTURES[kind]["result"].read_text(encoding="utf-8"))

    # TP-NL: saved text pages without a layout. pdf-pages-v1 holds lines only (the pipe table is restored on load), -v2-tables adds saved page tables.
    pipe_lines = ["Itemised statement", "Description | Amount", "Coffee beans | 14.50", "Filter papers | 3.20"]
    plain_lines = ["Quarterly summary", "Description Amount", "Coffee beans 14.50", "Filter papers 3.20"]
    claimed = _vision_tables_of([{"id": f"page-2-line-{index}", "text": text} for index, text in enumerate(plain_lines, 1)])
    for version, pages in (("pdf-pages-v1", [_text_page(1, pipe_lines), _text_page(2, plain_lines)]),
                           ("pdf-pages-v2-tables", [_text_page(1, pipe_lines, {"version": 1, "origin": "text_separators", "tables": []}), _text_page(2, plain_lines, claimed)])):
        add(version, version, "pdf", "tpnl", "Coffee", {"parser_version": version, "input_hash": None, "page_hashes": [], "transcription_method": "pdf_pages", "pages": pages, "issues": []})
    # pdf-pages-v3-layout and v4: today's reading of TP-1 (no indent on an embedded line), the version string as written.
    for version in ("pdf-pages-v3-layout", "pdf-pages-v4-indent"):
        body = copy.deepcopy(real("tp1"))
        body["parser_version"] = version
        add(version, version, "pdf", "tp1", "SYNTH", body)
    # A page of a PDF read by the vision model (an image page inside a PDFResult), the current writer's shape.
    add("pdf-v4-vision-page", "pdf-pages-v4-indent", "pdf", "mx1", "FIRST", copy.deepcopy(real("mx1")))
    # Combined images: receipt-images-v1 (no tables, no indent), -v2-tables (tables, no indent), -v3-indent (today's combine_pages).
    group = capture("group")
    for version in ("receipt-images-v1", "receipt-images-v2-tables", "receipt-images-v3-indent"):
        body = copy.deepcopy(group)
        body["parser_version"] = version
        for page in body["pages"]:
            if version != "receipt-images-v3-indent":
                page["lines"] = _without_indent(page["lines"])
            if version != "receipt-images-v3-indent":
                page.pop("regions", None)
            if version == "receipt-images-v1":
                page.pop("vision_tables", None)
        add(version, version, "group", "group", "Coffee", body)
    # Images: v4 (a title, no tables, no indent), v5-text (no tables, no indent), v6-tables (tables, no indent), v7-indent (today's capture).
    image = capture("image")
    for version in ("receipt-vision-v4", "receipt-vision-v5-text", "receipt-vision-v6-tables", "receipt-vision-v7-indent"):
        body = copy.deepcopy(image)
        body["parser_version"] = version
        if version != "receipt-vision-v7-indent":
            body["lines"] = _without_indent(body["lines"])
            body.pop("regions", None)
        if version in ("receipt-vision-v4", "receipt-vision-v5-text"):
            body.pop("vision_tables", None)
        if version == "receipt-vision-v4":
            body["title"] = "Gacha's Breakfast Bar"
        add(version, version, "image", "receipt", "Coffee", body)
    add("receipt-ocr-v1", "receipt-ocr-v1", "image", "receipt", "Coffee", None)  # built with the document's blob hash by `install`
    return result


def bind_hash(saved, blob_hash):
    """Give a saved reading the blob hash of its document (a PDFResult's or ReceiptResult's `input_hash`), where it is not a real reading's own."""
    body = saved["result"]
    if saved["name"] == "receipt-ocr-v1":
        saved["result"] = _ocr_reading(blob_hash)
    elif saved["kind"] == "pdf" and saved["source"] == "tpnl":
        body["input_hash"] = blob_hash
    return saved


def install(store, document, saved, status="succeeded"):
    """Write one saved reading straight into a library, in the shape the old code wrote: a `parse_runs` row (and no run folder content): returns its run id."""
    import uuid

    from home_manager.library.storage import now
    run_id = uuid.uuid4().hex
    options = {"clockwise_rotation": 0, "vision": {}}
    body = saved["result"]
    if saved["kind"] == "group":
        options["pages"] = body["page_hashes"]
    with store.connection() as db:
        db.execute("INSERT INTO parse_runs(id,blob_hash,parser_version,options_json,status,created_at,updated_at,result_json) VALUES(?,?,?,?,?,?,?,?)",
                   (run_id, document["current_hash"], saved["version"], json.dumps(options, sort_keys=True), status, now(), now(), json.dumps(body)))
    return run_id


def check_inputs():
    """The committed inputs are the committed bytes (the contract's premise before anything is captured)."""
    from reading_format_fixtures import sha256_of
    assert {name: sha256_of(path) for name, path in INPUT_FILES.items()} == INPUT_HASHES


# --- Version pins (FR-20, SC-18): golden shared pages, one per (producer, saved version or shape) ----------------------------------------------------------------------
#
# Each golden names the producer and the version string of the producer that made it. `check_pins()` makes every pin again with the real producers and fails, naming the
# (producer, saved version) pair, when a golden's version is not the producer's current one or when the output differs. An output may change only with a new version string
# and a golden written again by `write_pins()`; that is a deliberate act (tests/test_shared_page.py "pins").

PINS = pathlib.Path(__file__).resolve().parent / "reading_stages_data" / "pins"
PIN_GENERATORS = ("statement", "bill", "paystub", "receipt", "investment")
PIN_PDF_VERSIONS = ("pdf-pages-v3-layout", "pdf-pages-v4-indent")
PIN_IMAGE_VERSIONS = ("receipt-vision-v4", "receipt-vision-v5-text", "receipt-vision-v6-tables", "receipt-vision-v7-indent",
                      "receipt-images-v1", "receipt-images-v2-tables", "receipt-images-v3-indent", "receipt-ocr-v1")
PIN_PRODUCERS = {"pdf-converter": lambda: page_converters.PDF_CONVERTER_VERSION, "saved-image-converter": lambda: page_converters.SAVED_IMAGE_CONVERTER_VERSION}
# SL-05: each format parser, its version string read from the registry, pinned for its main and its rescue shape.
PIN_PRODUCERS.update({parser.NAME: (lambda parser=parser: parser.VERSION) for parser in format_parsers.FORMAT_PARSERS.values()})
_PIN_SOURCES = {}


def read_pdf_pages(pages):
    """`make_pdf` pages (a generator case's, or a string for a text page) read by the real PDF reader with no model, in a temporary folder with no library: the loaded `PDFResult`."""
    import tempfile

    from home_manager.documents.pdf_reader import complete_pdf, read_result, worker
    from home_manager.library.storage import digest_file
    with tempfile.TemporaryDirectory(prefix="hm-pins-") as temporary:
        folder = pathlib.Path(temporary)
        make_pdf(folder / "fixture.pdf", pages)
        worker(str(folder / "fixture.pdf"), folder)
        complete_pdf(folder, config=None, digest=digest_file(folder / "fixture.pdf"))
        return read_result(json.loads((folder / "result.json").read_text(encoding="utf-8")))


def generator_reading(kind, index=0):
    """One generator case read by `read_pdf_pages`."""
    import importlib
    generator = importlib.import_module({"statement": "table_engine_generator"}.get(kind, f"{kind}_engine_generator"))
    return read_pdf_pages(generator.layout(index).pages)


def pin_sources():
    """The readings the pins are made from: {name: loaded `PDFResult` or `ReceiptResult`}. The text PDFs are the generators' case 0; every other reading is one of the
    thirteen saved readings of SC-09 (`saved_readings`) with its blob hash bound, loaded as every later load sees it (`read_result`)."""
    if not _PIN_SOURCES:
        from home_manager.documents.pdf_reader import read_result
        tp1 = generator_reading("statement")
        _PIN_SOURCES.update({f"generator-{kind}": generator_reading(kind) for kind in PIN_GENERATORS})
        vision_text = _text_page(2, ["Scanned page", "Coffee 14.50"])
        vision_text.update(method="vision_model")
        mixed = {"parser_version": "pdf-pages-v4-indent", "input_hash": "1" * 64, "page_hashes": [], "transcription_method": "pdf_pages",
                 "pages": [_text_page(1, ["Statement", "Total 3.00"]), vision_text], "issues": []}
        for name, saved in saved_readings(lambda source: {"tp1": tp1.model_dump(mode="json"), "mx1": mixed}[source]).items():
            bind_hash(saved, "0" * 64)
            _PIN_SOURCES[name] = read_result(copy.deepcopy(saved["result"]))
    return _PIN_SOURCES


def with_version(result, version):
    """The same reading as saved under another PDF version string (the layout is the same shape in v3 and v4)."""
    return result.model_copy(update={"parser_version": version})


def saved_image_pages(reading):
    """The shared pages the saved-image converter gives a reading: an image reading as a whole, or a PDF reading's image pages (every page of a group)."""
    if hasattr(reading, "pages"):
        return [page_converters.convert_saved_image_page(page, reading.parser_version) for page in reading.pages if page.method == "vision_model"]
    return page_converters.convert_saved_image(reading)


def pin_cases():
    """[(producer, saved version or shape, make)] where `make()` is the list of shared pages the producer gives the reading."""
    cases = []
    for version in PIN_PDF_VERSIONS:
        for kind in PIN_GENERATORS:
            cases.append(("pdf-converter", f"{version}.{kind}",
                          lambda kind=kind, version=version: [page_converters.convert_layout(page, version) for page in pin_sources()[f"generator-{kind}"].pages]))
    for version in ("pdf-pages-v1", "pdf-pages-v2-tables"):
        cases.append(("pdf-converter", version, lambda version=version: [page_converters.convert_layout(page, version) for page in pin_sources()[version].pages]))
    for version in PIN_IMAGE_VERSIONS:
        cases.append(("saved-image-converter", version, lambda version=version: saved_image_pages(pin_sources()[version])))
    cases.append(("saved-image-converter", "pdf-pages-v4-indent.vision-page", lambda: saved_image_pages(pin_sources()["pdf-v4-vision-page"])))
    cases.extend(parser_pin_cases())
    return cases


def pin_golden(producer, saved, make):
    pages = make()
    assert pages, f"{producer} x {saved}: the pin has no page"
    return {"producer": producer, "version": PIN_PRODUCERS[producer](), "saved": saved, "pages": json.loads(json.dumps([page.model_dump(mode="json") for page in pages]))}


def pin_path(directory, producer, saved):
    return pathlib.Path(directory) / producer / f"{saved}.json"


def write_pins(directory=PINS):
    """Write every golden again from today's producers: run only when an output deliberately changed (with its new version string)."""
    for producer, saved, make in pin_cases():
        path = pin_path(directory, producer, saved)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(pin_golden(producer, saved, make), sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8", newline="")


def check_pins(directory=PINS):
    """Make every pin again with the real producers; AssertionError naming each failing (producer, saved version) pair: no golden, a golden naming another version
    than the producer's current one, or a different output under the same version string."""
    failures = []
    for producer, saved, make in pin_cases():
        path = pin_path(directory, producer, saved)
        if not path.is_file():
            failures.append(f"{producer} x {saved}: no golden file")
            continue
        try:
            golden, made = json.loads(path.read_text(encoding="utf-8")), pin_golden(producer, saved, make)
        except Exception as error:  # noqa: BLE001 - a producer that raises on a pinned reading is a failed pin, named
            failures.append(f"{producer} x {saved}: {type(error).__name__} while making or reading the pin")
            continue
        if golden.get("producer") != producer or golden.get("version") != made["version"]:
            failures.append(f"{producer} x {saved}: the golden names {golden.get('version')}, the producer is {made['version']}")
        elif golden != made:
            failures.append(f"{producer} x {saved}: the output changed and the version string ({made['version']}) did not")
    assert not failures, "version pins failed:\n" + "\n".join(failures)


# --- SL-03: what the handoff, viewer and search read, compared with the committed characterization (CK-TYPE.6, SC-09, SC-14.1) -------------------------------------------------

def baseline():
    """`reading_stages_baseline` as a module (its capture functions), with `table_finder_baseline` left as it was: importing the script replaces that module's `capture`."""
    import table_finder_baseline as tfb
    original = tfb.capture
    try:
        import reading_stages_baseline as module
    finally:
        tfb.capture = original
    return module


def check_tax_evidence(record):
    """CH-2 and CH-4 predate 087 and 088. Check the new columns before comparing the original capture, including its hashes."""
    check_unconfirmed_receipts(record.get("ledger", {}).get("receipts", []))
    for receipt in record.get("ledger", {}).get("receipts", []):
        assert receipt.pop("read_tax_source") == "printed"
        assert receipt.pop("tax_legend_json") is None


def golden_part(node, key):
    """One part of a bounded golden node (`reading_stages_baseline.bounded`): a small value is kept whole, a large one keeps its parts."""
    return node["parts"][key] if isinstance(node, dict) and "parts" in node else node[key]


def golden_item(node, index):
    return node["items"][index] if isinstance(node, dict) and "items" in node else node[index]


def handoff_pages(result):
    """What `reading_stages_baseline.page_captures` holds of each page, without the `PageView` (that is the engines' slice): method, line ids, `native_page`, `project_page`."""
    from home_manager.documents.layout_context import native_page, project_page
    base = baseline()
    found = []
    for page in result.pages:
        entry = {"number": page.number, "method": page.method, "line_ids": [line.id for line in page.lines], "native_page": native_page(page),
                 "layout_issues": list(page.layout.issues) if page.layout else None, "layout_tables": len(page.layout.tables) if page.layout else None,
                 "vision_tables": len(page.vision_tables.tables) if page.vision_tables else 0}
        if page.layout is not None:
            lines, tables = project_page(page)
            entry["project_page"] = {"lines": [line.model_dump() for line in lines], "tables": base.plain(tables)}
        found.append(entry)
    return found


HANDOFF_KEYS = ("evidence_lines", "evidence_tables", "context_tables", "citation_lines", "viewer_context", "saved_lines")


def handoff_differences(result, payload, golden):
    """The differences between what the handoff, viewer and search read of a loaded reading now and `golden` (one CH-1 case's or CH-4 reading's capture): a list of
    "key: ..." strings, empty when every item is equal. `payload`: the JSON the reading was loaded from."""
    base = baseline()
    now = base.evidence_captures(result, payload)
    differences = [f"{key}: differs" for key in HANDOFF_KEYS if base.bounded(now[key], depth=3) != golden[key]]
    if hasattr(result, "pages"):
        pages = handoff_pages(result)
        node = golden["pages"]
        for index, entry in enumerate(pages):
            expected = golden_item(node, index)
            differences.extend(f"page {entry['number']} {key}: differs" for key, value in entry.items() if base.bounded(value, depth=5) != golden_part(expected, key))
    return differences


# --- SL-04: a minimal shared page for the tests that fake one (plan P12, H1) --------------------------------------------------------------------------------------------

def fake_shared_page(number=1, position_review="columns_only"):
    """A minimal valid `SharedPage` with positions (no pieces, no lines) and the given position review, for a test that used to fake a page with a
    `SimpleNamespace` layout: `eligibility` is `eligible`, the mapping to the preview is the identity."""
    from home_manager.documents.shared_page import SharedPage, Source
    return SharedPage(number=number, source=Source(reader="pdf_text", path="pdf", producer="pdf-converter", producer_version="pdf-converter-1"), text="", lines=[],
                      coordinate_system="pdf_canvas", to_preview=(1.0, 0.0, 0.0, 1.0, 0.0, 0.0), position_review=position_review, eligibility="eligible")


def shared_page_view(page):
    """`PageView` of a page's shared page, in the shape of `reading_stages_baseline.page_view` (rows hold piece ids, a PDF word's id verbatim): CK-STATIC.1a(iii)."""
    from home_manager.documents.page_converters import shared_of
    from home_manager.documents.table_engine import PageView
    view = PageView(shared_of(page))
    return {"rows": [[piece.id for piece in row] for row in view.rows], "baseline": view.baseline, "box": view.box, "size": view.size, "row_baseline": view.row_baseline,
            "line_of": view.line_of, "row_of": view.row_of}


def bounded_differences(now, golden, path=(), ignore=lambda path: False):
    """The paths where two `reading_stages_baseline.bounded` captures differ, going down through the parts both keep and skipping the paths `ignore` names."""
    if now == golden:
        return []
    if isinstance(now, dict) and isinstance(golden, dict) and "parts" in now and "parts" in golden:
        return [found for key in sorted({*now["parts"], *golden["parts"]}) if not ignore((*path, key))
                for found in bounded_differences(now["parts"].get(key), golden["parts"].get(key), (*path, key), ignore)]
    return [path]


def internal_views(path):
    """The one part of a finance layer's reading the characterization holds that is not a recorded output: `prepared`, the engine's tokenized pages with their `PageView`s, which
    CH-1 dumped attribute by attribute (a view's `layout`, a line's words, as the PDF reader's own models). The views' own rows, baselines and sizes are compared through the
    pages' `page_view` (CK-STATIC.1a(iii)), and every row and cell the layers record through the parts beside it."""
    return len(path) == 3 and path[0] == "finance" and path[2] == "prepared"


def pdf_differences(result, payload, golden, currency="USD", statement_type="bank"):
    """The differences between everything that reads a loaded PDF reading now (the saved result, the pages and their `PageView`s, the handoff and viewer reads, the five engines
    and the seven finance layers) and `golden` (one CH-1 case's `read`): a list of paths, empty when every item is equal (SC-14.1). Only `internal_views` is not compared."""
    from unittest import mock
    base = baseline()
    with mock.patch.object(base, "page_view", shared_page_view):
        now = base.bounded_case(base.capture_pdf(result, payload, currency, statement_type))
    return ["/".join(path) for key in sorted({*now, *golden}) for path in bounded_differences(now.get(key), golden.get(key), (key,), internal_views)]


def record_differences(model, kind, index, golden):
    """The differences between a generator case's Record now (`reading_stages_baseline.recorded`: the run, its evidence links, the ledger rows and every request body) and
    `golden` (CH-1's `record` of the case), as a list of the keys that differ."""
    from unittest import mock

    import table_finder_baseline as tfb
    base = baseline()
    with mock.patch.object(tfb, "capture", base.recording_capture):
        now = json.loads(base.canonical(base.recorded(model, kind, index)))
    return [f"record.{key}: differs" for key in sorted({*now, *golden}) if now.get(key) != golden.get(key)]


# --- SL-05: the format parsers' pins (FR-20, SC-18: each format parser x main and rescue shape) -----------------------------------------------------------------------------

PIN_TABLE = {"header_rows": [{"line_index": 0, "cells": ["Item", "Price"]}], "rows": [{"line_index": 1, "cells": ["Coffee", "3.50"]}]}
PIN_FRAME_SIZE = (800, 600)
PIN_SPANS = {"spans": [{"bbox_2d": [40, 40, 200, 70], "text_content": "Corner Cafe", "handwritten": False},
                       {"bbox_2d": [40, 100, 140, 128], "text_content": "Coffee", "handwritten": False},
                       {"bbox_2d": [600, 100, 700, 128], "text_content": "$3.50", "handwritten": False},
                       {"bbox_2d": [60, 140, 160, 168], "text_content": "Oat milk", "handwritten": False},
                       {"bbox_2d": [40, 180, 140, 208], "text_content": "Total", "handwritten": False},
                       {"bbox_2d": [600, 180, 700, 208], "text_content": "$3.50", "handwritten": False}]}
# The same pieces as a `spotting` reply: each piece's text and the eight `<|LOC_n|>` tokens of its corners (0 - 1000 of the image, PIN_FRAME_SIZE here), the pieces on lines.
PIN_SPOTTING = "\n".join(entry["text_content"] + "".join(f"<|LOC_{round(value * 1000 / side)}|>" for value, side in zip(
    (left, top, right, top, right, bottom, left, bottom), (PIN_FRAME_SIZE[0], PIN_FRAME_SIZE[1]) * 4))
    for entry in PIN_SPANS["spans"] for left, top, right, bottom in [entry["bbox_2d"]])
# (format, attempt) -> the reply text a model gives for that attempt; the rescue text is the shape the second call asks for.
PIN_REPLIES = {
    ("v7-lines", "main"): json.dumps({"lines": [{"text": "Item | Price", "indent": 0}, {"text": "Coffee | 3.50", "indent": 0}, {"text": "Two\nlines", "indent": 1}, {"text": "Note", "indent": 3}],
                                      "tables": [PIN_TABLE]}),
    ("v7-lines", "rescue"): json.dumps({"lines": [{"text": "Line one", "indent": 0}, {"text": "Line two", "indent": 1}]}),
    ("v6-text", "main"): json.dumps({"full_text": "  Item | Price\nCoffee | 3.50\nTotal 3.50", "tables": [PIN_TABLE]}),
    ("v6-text", "rescue"): json.dumps({"full_text": "Fallback one\n  Fallback two"}),
    ("layout-text", "main"): json.dumps({"full_text": "Corner Cafe\n\tCoffee\t3.50\n\t\tOat milk", "tables": []}),
    ("layout-text", "rescue"): json.dumps({"full_text": "Fallback\n\tTwo\t2.00"}),
    ("spans", "main"): json.dumps(PIN_SPANS),
    ("spans", "rescue"): json.dumps(PIN_SPANS),
    ("spotting", "main"): PIN_SPOTTING,
    ("spotting", "rescue"): PIN_SPOTTING,  # spotting has no rescue shape: the reply of "rescue" is parsed as "main"
}


def parser_pin_cases():
    """[(parser name, shape, make)]: one per format parser and shape. The spans and spotting pins carry boxes, mapped by a preview turned 90 degrees clockwise and scaled by one half."""
    frame = format_parsers.ImageFrame.of(PIN_FRAME_SIZE, 90, 0.5)
    return [(parser.NAME, attempt, lambda parser=parser, name=name, attempt=attempt: [parser(PIN_REPLIES[(name, attempt)], attempt=attempt, frame=frame if name in ("spans", "spotting") else None)])
            for name, parser in format_parsers.FORMAT_PARSERS.items() for attempt in ("main", "rescue")]


# --- SL-07: doubles for the concurrency and recovery scenarios (SC-20 - SC-22) -----------------------------------------------------------------------------------------

WAIT = 10  # seconds: every wait in a thread test has this timeout, so a hang fails the test instead of blocking it


class Crash(BaseException):
    """A crash outside `ReceiptService.run`'s handlers (`except Exception`): the row stays `running` and the folder keeps what was written (contract Doubles "Crash")."""


class Thread(threading.Thread):
    """A thread that keeps whatever ends it, `BaseException` included, and is joined with a timeout (`finish`)."""

    def __init__(self, name, target):
        super().__init__(name=name, daemon=True)
        self.target, self.error = target, None

    def run(self):
        try:
            self.target()
        except BaseException as exc:  # noqa: BLE001 - the test inspects it
            self.error = exc

    def finish(self):
        """Join (at most WAIT seconds, failing the test if the thread is still running) and return the error that ended it, or None."""
        self.join(WAIT)
        assert not self.is_alive(), f"thread {self.name} did not finish in {WAIT} s"
        return self.error


class Gate:
    """The `response_gate` of `local_model` with a say in the order. The model server calls `wait` for each vision request, after recording it; the n-th request to arrive is held until the
    test has admitted at least n of them. With `Served` as the model's `raw_outputs`, replies are given in arrival order and the test can wait for each to be taken. Never sleeps."""

    def __init__(self):
        self.condition, self.arrived, self.admitted, self.served = threading.Condition(), 0, 0, 0

    def wait(self, timeout=None):
        with self.condition:
            self.arrived += 1
            ticket = self.arrived
            self.condition.notify_all()
            self.condition.wait_for(lambda: ticket <= self.admitted, timeout)

    def admit(self, count):
        with self.condition:
            self.admitted = count
            self.condition.notify_all()

    def set(self):
        """What the model fixture's teardown calls on a `response_gate`: let every request through."""
        self.admit(10**6)

    def wait_arrived(self, count):
        with self.condition:
            assert self.condition.wait_for(lambda: self.arrived >= count, WAIT), f"fewer than {count} requests reached the model in {WAIT} s"

    def wait_served(self, count):
        with self.condition:
            assert self.condition.wait_for(lambda: self.served >= count, WAIT), f"fewer than {count} replies were given in {WAIT} s"


class Served(list):
    """The replies a model double gives in call order; each one taken tells its `gate`."""

    def __init__(self, gate, replies):
        super().__init__(replies)
        self.gate = gate

    def pop(self, *position):
        reply = super().pop(*position)
        with self.gate.condition:
            self.gate.served += 1
            self.gate.condition.notify_all()
        return reply
