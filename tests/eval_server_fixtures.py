"""Synthetic fixtures of specs/eval-model-servers (test-contract.md "Doubles", "Fixtures"; plan "Vertical slices" SL-01).

Used by tests/eval_model_servers_baseline.py (the characterization CH-1 – CH-8, run once on START_HEAD before any `evals/` or `src/` change of the feature) and by the
later slices' tests. Plain functions and context managers, so the baseline script can run them outside pytest; tests wrap them in `pytest` fixtures of their own.
Synthetic data only: nothing under the user's library, `P:\\Finances` or the donated corpus `P:\\EvalCorpus` is read, and every server is a loopback double.

  servers(...)           the labelled doubles of the contract: A, B, A2, A3 and a native-API-less one, all started **before** any request is sent
                         (starting one clears `residency._unsupported`, tests/model_server.py), each wrapped for C-ORDER and the fault knob
  Order                  C-ORDER: one log, one lock and one counter over every server: `(seq, server label, method, path, body bytes)`, GETs included
  Server.knob            the fault knob: `unload_status`, `listing_status`, once or always (`Server.fail(...)`); `Server.stop()` is the third fault
  loaded_over_time       the independent replay C-ORDER-EMPTY is built from (the fake's initial `loaded`, then every 2xx load and unload)
  spotting_answer        a `spotting` reply from (text, eight corner values) pieces: the plain layout, PaddleX's annotated one, or the plain one with markers
  CH5_PORTS              fixed loopback ports for A and B, because `model_identity` hashes `base_url` (plan SL-01; the dining-receipt baseline's precedent)
  FX-SYN, FX-SUB         `make_synthetic`, `sub_cases`, `make_sub`        FX-CFG-TODAY `config_today`        FX-IMG `make_images`
  FX-MARK, C-TREE        re-exported from tests/stage_replay_fixtures.py   `strip`/`mask`  the CH strip and mask rules (stage-replay's, plus the task suite's latency)
"""

from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import socket
import threading
from urllib.parse import unquote

from PIL import Image, ImageDraw

import model_server
from model_server import start_model_server
import stage_replay_fixtures as fx

ROOT = Path(__file__).resolve().parent.parent
CH5_PORTS = {"A": 18651, "B": 18652}  # CH-5 and SL-04's sc21_1, sc21_9, sc21_10: the same fingerprints need the same base_url.
EMBED = "synthetic-embed"
# What A lists: the contract's models and the two of today's evals/models.toml (FX-CFG-TODAY), so the example config's models are listed too.
A_MODELS = ["synthetic-vision", "synthetic-reasoner", "synthetic-judge", "qwen2.5-vl-7b-instruct", "qwen3-8b"]
A_LOADED = ("synthetic-reasoner", EMBED)  # "Starts with the reasoning model loaded"; the embedding model stays loaded throughout.
B_MODELS = ["paddle-ocr-vl"]
# llama-server's listing entry carries `meta` (U-4); the stock double's `owned_by` is "synthetic", which is not asserted anywhere.
B_META = {"n_params": 958_000_000, "size": 1_818_000_000}
# What GET /api/v0/models/<id> answers on a native-API server: LM Studio's details (architecture, quantization). No `state`: it is in VOLATILE_METADATA.
DETAILS = {"object": "model", "type": "llm", "publisher": "synthetic", "arch": "synthetic-arch", "compatibility_type": "gguf", "quantization": "Q4_K_M",
           "max_context_length": 8192}
EVALS_TOML = ROOT / "evals" / "models.toml"
TODAY_URL = 'base_url = "http://127.0.0.1:1234/v1"'


# --- C-ORDER ---------------------------------------------------------------------------------------------------------------------------------------------------

class Order:
    """C-ORDER: every request every started server receives, in arrival order: `(seq, server label, method, path, body bytes)`, GET included. One lock and one counter
    for all servers. `status[seq]` is the status code the server answered (the faults answer 500, so the replay must not count them)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.entries = []
        self.status = {}

    def add(self, label, method, path, body):
        with self.lock:
            seq = len(self.entries) + 1
            self.entries.append((seq, label, method, path, body))
            return seq

    def mark(self):
        """The count of entries so far: pass it as `after` to see only what came later."""
        with self.lock:
            return len(self.entries)

    def since(self, after=0, label=None):
        with self.lock:
            return [entry for entry in self.entries[after:] if label is None or entry[1] == label]

    def method_paths(self, after=0, label=None):
        """[(method, path)] since `after`, optionally one server's: the log CH-5 keeps."""
        return [(entry[2], entry[3]) for entry in self.since(after, label)]

    def posts(self, after=0, label=None, path="/v1/chat/completions"):
        return [entry for entry in self.since(after, label) if entry[2] == "POST" and entry[3] == path]

    def ok(self, entry):
        return 200 <= self.status.get(entry[0], 0) < 300


def loaded_over_time(order, label, initial, upto=None):
    """C-ORDER-EMPTY's replay: the set of models loaded on server `label` after each of its requests: `[(seq, frozenset)]`, from `initial` (the fake's `loaded`), applying every
    `load` and `unload` that answered 2xx (a failed one changes nothing). `upto` stops at that seq (inclusive)."""
    held, found = set(initial), []
    for entry in order.since(0, label):
        seq, _, method, path, body = entry
        if upto is not None and seq > upto:
            break
        if method == "POST" and order.ok(entry):
            if path == "/api/v1/models/load":
                held.add(json.loads(body)["model"])
            elif path == "/api/v1/models/unload":
                held.discard(json.loads(body)["instance_id"])
        found.append((seq, frozenset(held)))
    return found


class Knob:
    """The fault knob of one LM Studio double (contract "Unload/listing failure"): the next unload answers `unload_status` with a fixed 1000-character body, and the next native listing
    answers `listing_status`; `once` makes each fault last for one request, otherwise it lasts until `clear()`."""

    def __init__(self):
        self.unload_status = self.listing_status = None
        self.once = True

    def set(self, unload_status=None, listing_status=None, once=True):
        self.unload_status, self.listing_status, self.once = unload_status, listing_status, once

    def clear(self):
        self.unload_status = self.listing_status = None

    def take(self, which):
        """The status the next request of kind `which` ("unload" or "listing") must answer with, or None; a `once` fault is used up."""
        status = getattr(self, f"{which}_status")
        if status is not None and self.once:
            setattr(self, f"{which}_status", None)
        return status


FAULT_BODY = b"E" * 1000


# --- The labelled doubles ---------------------------------------------------------------------------------------------------------------------------------------

class Server:
    """One started double: `label`, `url` (http://127.0.0.1:PORT/v1), `state` (tests/model_server.py's), `knob`, `stop()` (idempotent)."""

    def __init__(self, label):
        self.label, self.state, self.knob = label, None, Knob()
        self.port = self.url = self._stop = None

    def stop(self):
        stop, self._stop = self._stop, None
        if stop is not None:
            stop()

    def fail(self, unload_status=None, listing_status=None, once=True):
        self.knob.set(unload_status, listing_status, once)

    @property
    def native(self):
        return self.state.get("native")

    @property
    def netloc(self):
        return f"127.0.0.1:{self.port}"


def start_labelled(label, order, port=0, native=False, models=None, meta=None, details=None, owned_by=None):
    """One double wrapped for C-ORDER and the knob. The wrapper is `stage_replay_fixtures.recording_model`'s idea: `model_server.ModelServer` is swapped for one whose handler
    logs the request (the body bytes before `json.loads`), then lets the original handler answer, except where a fault answers or `/api/v0/models/<id>` (which the stock double
    does not serve, and a native-API server does) is asked. `owned_by` (SL-06, additive) makes `/v1/models` answer with that `owned_by` in every entry, as llama-server's does
    (`llamacpp`); unset, the stock double's answer is untouched."""
    server = Server(label)
    real = model_server.ModelServer

    class Recording(real):
        def __init__(self, address, handler):
            class Keeping(handler):
                def respond(self, status, body, content_type):
                    order.status[self.seq] = status
                    super().respond(status, body, content_type)

                def do_GET(self):
                    self.seq = order.add(label, "GET", self.path, b"")
                    native = server.state.get("native")
                    if self.path == "/api/v1/models" and native is not None and (status := server.knob.take("listing")) is not None:
                        self.respond(status, FAULT_BODY, "application/json")
                        return
                    if self.path.startswith("/api/v0/models/") and native is not None:
                        model = unquote(self.path[len("/api/v0/models/"):])
                        self.respond(200, json.dumps({"id": model, **(details or DETAILS)}).encode(), "application/json")
                        return
                    if self.path == "/v1/models" and owned_by is not None and server.state.get("models") is not None:  # llama-server's listing says `llamacpp`.
                        body = {"object": "list", "data": [{"id": model, "object": "model", "owned_by": owned_by, "created": 0, "meta": server.state["model_meta"]}
                                                           for model in server.state["models"]]}
                        self.respond(200, json.dumps(body).encode(), "application/json")
                        return
                    super().do_GET()

                def do_POST(self):
                    raw = self.rfile.read(int(self.headers["Content-Length"]))
                    self.seq = order.add(label, "POST", self.path, raw)
                    self.rfile = io.BytesIO(raw)
                    if self.path == "/api/v1/models/unload" and server.state.get("native") is not None and (status := server.knob.take("unload")) is not None:
                        self.respond(status, FAULT_BODY, "application/json")
                        return
                    super().do_POST()

            super().__init__(address, Keeping)

    model_server.ModelServer = Recording
    try:
        state, stop = start_model_server(port)
    finally:
        model_server.ModelServer = real
    server.state, server._stop = state, stop
    server.port = int(state["config"].base_url.split(":")[2].split("/")[0])
    server.url = state["config"].base_url
    if models is not None:
        state["models"] = list(models)
    if meta is not None:
        state["model_meta"] = dict(meta)
    if native:
        state["native"] = {"loaded": set(A_LOADED), "types": {EMBED: "embedding"}, "calls": []}
    return server


def closed_port():
    """A loopback port taken from a socket that was bound and then closed: nothing listens on it."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Servers:
    """What `servers()` yields: the started doubles by label (`servers["A"]`, `servers.A`), the shared C-ORDER `order`, and the `closed` URL of a port nothing listens on."""

    def __init__(self, order):
        self.order, self.by_label, self.closed = order, {}, f"http://127.0.0.1:{closed_port()}/v1"

    def __getitem__(self, label):
        return self.by_label[label]

    def __getattr__(self, label):
        try:
            return self.by_label[label]
        except KeyError:
            raise AttributeError(label) from None

    def __iter__(self):
        return iter(self.by_label.values())


# label -> (native API on, the models it lists, the listing's `meta`)
KINDS = {"A": (True, A_MODELS, None), "A2": (True, A_MODELS, None), "A3": (True, A_MODELS, None), "B": (False, B_MODELS, B_META), "N": (False, A_MODELS, None)}


@contextmanager
def servers(labels=("A", "B"), fixed=False, owned_by=None):
    """Start the doubles named by `labels` (A, B, A2, A3 or N, the `[server] base_url` without the native API) all together, **before** any request: starting one clears
    `residency._unsupported`. `fixed=True` puts A and B on CH5_PORTS (the others on free ports). `owned_by` is `{label: owner}`: the `owned_by` that double's `/v1/models` entries
    carry (`{"B": "llamacpp"}` as llama-server's listing has it; unset keeps the stock double's). Every one is stopped on exit, however the block ends."""
    order = Order()
    found = Servers(order)
    try:
        for label in labels:
            native, models, meta = KINDS[label]
            found.by_label[label] = start_labelled(label, order, CH5_PORTS.get(label, 0) if fixed else 0, native, models, meta, owned_by=(owned_by or {}).get(label))
        yield found
    finally:
        for server in found:
            server.stop()


# --- spotting_answer ---------------------------------------------------------------------------------------------------------------------------------------------

def tokens(box):
    """`<|LOC_n|>` for each value of a piece's corners (x1, y1, x2, y2, x3, y3, x4, y4: TL, TR, BR, BL, 0 – 1000). A piece may hold any number of values or a non-integer one."""
    return "".join(f"<|LOC_{value}|>" for value in box)


def spotting_answer(pieces, layout="plain", separator="\n"):
    """A `spotting` reply (plan P2, U-1, U-3) for `pieces`, each `(text, [x1, y1, x2, y2, x3, y3, x4, y4])`.

    `plain`: the text, then its tokens, pieces joined by `separator` (so `separator=""` is the same reply with nothing between a piece's last token and the next text).
    `annotated`: PaddleX's, each `<|TEXT_START|>text<|TEXT_END|>` and `<|LOC_BEGIN|>` + tokens + `<|LOC_END|>`.
    `markers`: the plain layout with every token group inside `<|LOC_BEGIN|>`…`<|LOC_END|>`, the first text inside `<|TEXT_START|>`…`<|TEXT_END|>`, the second inside another
    control marker (`<|IMAGE_END|>`), and a trailing `</s>`."""
    if layout == "plain":
        parts = [text + tokens(box) for text, box in pieces]
    elif layout == "annotated":
        parts = [f"<|TEXT_START|>{text}<|TEXT_END|><|LOC_BEGIN|>{tokens(box)}<|LOC_END|>" for text, box in pieces]
    elif layout == "markers":
        around = [("<|TEXT_START|>", "<|TEXT_END|>"), ("<|IMAGE_END|>", "<|IMAGE_END|>")]
        parts = [(around[index][0] if index < 2 else "") + text + (around[index][1] if index < 2 else "") + f"<|LOC_BEGIN|>{tokens(box)}<|LOC_END|>"
                 for index, (text, box) in enumerate(pieces)]
    else:
        raise ValueError(f"Unknown layout: {layout}")
    return separator.join(parts) + ("</s>" if layout == "markers" else "")


# FX-SPOT's `two-rows` pieces (test-contract "Fixtures"); the reply files of the spotting slices are built from them.
TWO_ROWS = [("Bottled Water", [50, 100, 400, 100, 400, 130, 50, 130]), ("2.50", [800, 102, 900, 102, 900, 128, 800, 128]),
            ("Total", [50, 200, 160, 200, 160, 230, 50, 230]), ("2.50", [800, 200, 900, 200, 900, 230, 800, 230])]


# --- FX-SYN, FX-SUB, FX-CFG-TODAY, FX-IMG --------------------------------------------------------------------------------------------------------------------------

def make_synthetic(root):
    """FX-SYN: the 68-case synthetic corpus at `root`, marked synthetic; returns the Corpus."""
    return fx.make_synthetic(root)


def sub_cases(corpus):
    """FX-SUB's case ids `(c1, c2, c3)` in arrival order: the first two `scan` receipts (photos) and the first `native_pdf` case (it sends no vision request); `c3` is None
    in a corpus that holds no text PDF (the two-case FX-SUB `make_sub` builds by default)."""
    cases = corpus.cases(("admitted",), "all")
    scans = [case.id for case in cases if case.info.source_kind == "scan" and case.info.document_type == "receipt"]
    pdfs = [case.id for case in cases if case.info.source_kind == "native_pdf"]
    if len(scans) < 2:
        raise ValueError("The corpus has no two photo receipts.")
    return scans[0], scans[1], pdfs[0] if pdfs else None


def make_sub(source, destination, with_pdf=False):
    """FX-SUB: a marked corpus at `destination` holding `c1` and `c2` of `source` (and `c3` with `with_pdf`); returns the Corpus."""
    from evals.corpus import Corpus
    source = Corpus(source)
    c1, c2, c3 = sub_cases(source)
    return fx.make_sub(source.root, destination, [c1, c2, *([c3] if with_pdf else [])])


def config_today(destination, url):
    """FX-CFG-TODAY: a copy of today's evals/models.toml at `destination` with its server URL pointed at `url`; returns the path."""
    text = EVALS_TOML.read_text(encoding="utf-8")
    if TODAY_URL not in text:
        raise ValueError("evals/models.toml no longer names its server the way FX-CFG-TODAY expects.")
    destination = Path(destination)
    destination.write_text(text.replace(TODAY_URL, f'base_url = "{url}"', 1), encoding="utf-8", newline="\n")
    return destination


IMAGE_SIZES = [(600, 1200), (1600, 900), (4000, 3000), (1499, 1499), (1500, 1000), (1499, 1500)]


def make_images(folder):
    """FX-IMG: one plain PNG per size of IMAGE_SIZES (the U-2 table's inputs) in `folder`, named `<width>x<height>.png`; returns {(width, height): path}. Drawn with rectangles only
    (no font), so the bytes are the same on every computer."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    found = {}
    for width, height in IMAGE_SIZES:
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        for row in range(12):
            top = height * (row + 1) // 14
            draw.rectangle((width // 20, top, width // 20 + (width * (3 + row % 5)) // 10, top + max(4, height // 60)), fill=(80, 80, 80))
        path = folder / f"{width}x{height}.png"
        image.save(path, optimize=False, compress_level=9)
        found[(width, height)] = path
    return found


# --- FX-MARK, C-TREE ------------------------------------------------------------------------------------------------------------------------------------------------

marker, markers_in, seed_marked, tree, tree_of = fx.marker, fx.markers_in, fx.seed_marked, fx.tree, fx.tree_of
MARK_DIRECTORY = fx.MARK_DIRECTORY


def no_markers(data, markers):
    """C-NOTEXT: True when none of `markers` occurs in `data` (bytes or text), UTF-8 or JSON-escaped."""
    return not fx.markers_in(data, markers)


# --- The CH strip and mask rules ------------------------------------------------------------------------------------------------------------------------------------

RUN_ID = fx.RUN_ID
PORT = re.compile(r"127\.0\.0\.1:\d+")
FINGERPRINT = re.compile(r"\b[0-9a-f]{64}\b")
LATENCY = re.compile(r"(wall_seconds|latency_s|_ms|_seconds)(_p50|_p95)?$")
DROPPED = ("run_id", "started_at", "finished_at", "git")
IMAGE_DATA = re.compile(r"data:image/png;base64,([A-Za-z0-9+/=]+)")


def mask(text):
    """`text` with each run id replaced by `<run>` and each server port by `PORT`. Case ids are not masked: the synthetic corpus's are fixed."""
    return PORT.sub("127.0.0.1:PORT", RUN_ID.sub("<run>", text))


def strip(value):
    """`value` without the nondeterministic fields: run id, timestamps, git revision and every latency (`wall_seconds`, `latency_s`, a key ending `_ms` or `_seconds`), with an
    identity `fingerprint` replaced by `<fp>`, and every string masked."""
    if isinstance(value, dict):
        return {key: ("<fp>" if key == "fingerprint" and isinstance(item, str) else strip(item)) for key, item in value.items()
                if key not in DROPPED and not LATENCY.search(key)}
    if isinstance(value, list):
        return [strip(item) for item in value]
    return mask(value) if isinstance(value, str) else value


def strip_lines(text):
    """The lines of a results.jsonl text as stripped dicts."""
    return [strip(json.loads(line)) for line in text.splitlines()]


SECONDS = re.compile(r"(?<![\w.])\d+(?:\.\d+)? (?:s|ms)\b")


def mask_report(text):
    """report.md with the run id, git revision, dates and every duration ("0.4 s", "12 ms": the report's median and 95th percentile, "s / s" pairs) masked (the stage-replay rules
    and more) and the port too."""
    return SECONDS.sub("<time>", mask(fx.mask_report(text)))


def hash_images(raw):
    """A request body's text with each base64 image replaced by `sha256:<hex of the image bytes>` (as tests/reading_format_fixtures.py `dump_vision_requests` does)."""
    import base64
    return IMAGE_DATA.sub(lambda match: "sha256:" + hashlib.sha256(base64.b64decode(match.group(1))).hexdigest(), raw.decode("utf-8") if isinstance(raw, bytes) else raw)


def keep(value):
    """`value` as a kept run file needs it: ids and times set to fixed values (the keys stay, so the file still has its shape), latencies zeroed, fingerprints fixed, ports masked."""
    if isinstance(value, dict):
        kept = {}
        for key, item in value.items():
            if key == "run_id":
                kept[key] = "20260101T000000000000Z-000000"
            elif key in ("started_at", "finished_at"):
                kept[key] = "2026-01-01T00:00:00Z" if item else item
            elif key == "git":
                kept[key] = "unknown"
            elif key == "fingerprint" and isinstance(item, str):
                kept[key] = "0" * 64
            elif LATENCY.search(key) and isinstance(item, (int, float)) and not isinstance(item, bool):
                kept[key] = type(item)(0)
            else:
                kept[key] = keep(item)
        return kept
    if isinstance(value, list):
        return [keep(item) for item in value]
    return mask(value) if isinstance(value, str) else value

