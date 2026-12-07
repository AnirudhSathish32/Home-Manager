"""Synthetic fixtures of specs/stage-replay-evals (test-contract.md "Fixtures"; plan "Vertical slices" SL-01 and P-E, P9.3).

Used by tests/stage_replay_baseline.py (the characterization CH-1 – CH-4, run once on START_HEAD before any `evals/` change) and by the later slices' tests.
Every value is built from `evals.synthetic`, the repository's own generators and drawn pictures, so a test compares today's behaviour with what changed code
does with the same input. Synthetic data only: nothing under the user's library, `P:\\Finances` or the donated corpus `P:\\EvalCorpus` is read.

Fixtures (plain functions, so the baseline script can run them outside pytest; tests wrap them in `pytest` fixtures of their own):

  FX-SYN     `make_synthetic(root)`        evals.synthetic.create + the synthetic marker (written here only while evals.synthetic does not write it yet)
  FX-SUB     `sub_ids(corpus)`, `make_sub(...)`  five cases chosen by attribute; `make_sub` copies them into a corpus of their own
  FX-DON     `make_donated(root, work)`    unmarked donated-style corpus: intake init + two bundles (donor-a test, donor-b dev), both admitted
  FX-NOMARK  `make_nomark(src, dst)`       a copy of FX-SYN without the marker
  FX-REG     `add_regions(corpus)`         a two-region photo case (tests/reading_stages_fixtures.py `write_rg1`) with `rg1_replies()`
  FX-MX      `add_mx(corpus)`              a PDF with a text page and a scanned page (`write_mx1`), reply `mx1_reply()`
  FX-SC3     `add_sc3(corpus)`             an all-scanned PDF (`write_sc3`), replies `sc3_valid_replies()`
  FX-PDF-E   `make_pdf_e(corpus)`          a copy of one aligned text-PDF case whose PDF lacks one printed line (P-E)
  FX-STUB    `vision_reply`, `spans_reply`, `stub_outputs`, `reasoning_outputs`   scripted replies
  FX-MARK    `marker`, `markers_in`, `seed_marked`   private markers and the C-NOTEXT check
  C-TREE     `tree`, `tree_of`             the sorted (path, sha256) list of a folder
  recording_model                          `local_model` that also keeps each POST body's raw bytes (state["raw_requests"])
"""

from contextlib import contextmanager
import copy
import hashlib
import io
import json
from pathlib import Path
import re
import shutil

from evals import intake, synthetic
from evals.corpus import CaseInfo, Corpus, write_json
from home_manager.core.answers import Answers
from model_server import spans_answer, start_model_server, vision_answer
import model_server
import reading_stages_fixtures as rsf

MARK_DIRECTORY = "corpus-PRIVATE-PATH-7"  # FX-MARK: the corpus folder name in tests that look for a leaked path.
MARKER = re.compile(r"PRIVATE-[A-Za-z0-9_.-]+-[a-z_]+-\d+")


# --- C-TREE ---------------------------------------------------------------------------------------------------------------------------------------------------

def tree(root):
    """C-TREE: the sorted list of (relative posix path, sha256) of every file under `root`; [] when there is none."""
    root = Path(root)
    if not root.is_dir():
        return []
    return sorted((path.relative_to(root).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()) for path in root.rglob("*") if path.is_file())


def tree_of(corpus):
    return tree(corpus.root if isinstance(corpus, Corpus) else corpus)


# --- Strip and mask rules (test-contract "Characterization first") ---------------------------------------------------------------------------------------------

RUN_ID = re.compile(r"\d{8}T\d{12}Z-[0-9a-f]{6}")
CASE_ID = re.compile(r"\b[0-9a-f]{16}\b")
PORT = re.compile(r"127\.0\.0\.1:\d+")
LATENCY = re.compile(r"(wall_seconds|_ms|_seconds)(_p50|_p95)?$")
DROPPED_KEYS = ("run_id", "started_at", "finished_at", "git")


def mask_ids(text, seen=None):
    """`text` with each run id replaced by `<run>`, the server port by `PORT` and each 16-hex case id by `<case-N>` in order of first appearance
    (`seen` carries the numbering across several texts). A donated case's id is random, so no fixture can name it."""
    seen = {} if seen is None else seen
    text = PORT.sub("127.0.0.1:PORT", RUN_ID.sub("<run>", text))
    return CASE_ID.sub(lambda match: seen.setdefault(match.group(0), f"<case-{len(seen) + 1}>"), text)


def stripped(value):
    """`value` without the nondeterministic fields: run id, timestamps, git revision and every latency (a key `wall_seconds`, or ending `_ms` or `_seconds`,
    with its `_p50`/`_p95`)."""
    if isinstance(value, dict):
        return {key: stripped(item) for key, item in value.items() if key not in DROPPED_KEYS and not LATENCY.search(key)}
    if isinstance(value, list):
        return [stripped(item) for item in value]
    return value


def strip_lines(text, seen=None):
    """The lines of a results.jsonl or outputs.jsonl text as dicts: stripped, with ids masked."""
    return [json.loads(mask_ids(json.dumps(stripped(json.loads(line)), sort_keys=True), seen)) for line in text.splitlines()]


def strip_summary(text, seen=None):
    """summary.json as a dict: stripped (run id, timestamps, git, latency), ids masked."""
    return json.loads(mask_ids(json.dumps(stripped(json.loads(text)), sort_keys=True), seen))


def mask_report(text, seen=None):
    """report.md with the run id, git revision and latency masked, and ids masked."""
    text = re.sub(r"(Code )[0-9a-f]+|(Code )unknown", lambda match: (match.group(1) or match.group(2)) + "<git>", text)
    text = re.sub(r"\d+(?:\.\d+)? s / \d+(?:\.\d+)? s", "<time>", text)
    text = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", "<date>", text)
    return mask_ids(text, seen)


# --- FX-MARK --------------------------------------------------------------------------------------------------------------------------------------------------

def marker(case, stage, number=1):
    """A private marker `PRIVATE-<case>-<stage>-<n>`: a string no output of the suite may repeat (C-NOTEXT, SC-15, CK-PRIV)."""
    return f"PRIVATE-{case}-{stage}-{number}"


def markers_in(data, markers=None):
    """The markers found in `data` (bytes or text), in UTF-8 or JSON-escaped form. Without `markers`, every string of the marker shape."""
    raw = data if isinstance(data, bytes) else data.encode("utf-8")
    if markers is None:
        escaped = raw.decode("utf-8", "replace")
        return sorted(set(MARKER.findall(escaped)))
    return [text for text in markers if text.encode("utf-8") in raw or json.dumps(text)[1:-1].encode("ascii") in raw]


def seed_marked(case, lines, stage="reader"):
    """`lines` with a marker appended to each, so a stub reply carries text no artifact index or summary may hold: (marked lines, the markers)."""
    marked = [f"{line} {marker(case, stage, number)}" for number, line in enumerate(lines, 1)]
    return marked, [marker(case, stage, number) for number in range(1, len(lines) + 1)]


# --- FX-SYN, FX-NOMARK ----------------------------------------------------------------------------------------------------------------------------------------

def mark_synthetic(corpus):
    """Write the synthetic marker into `corpus.json` unless it is there (FR-04). `evals.synthetic.create` writes it itself, so this does nothing for FX-SYN; it
    marks the corpora that tests assemble by copying cases (`make_sub`; the marker's key is `synthetic`, plan P6)."""
    manifest = corpus.manifest()
    if manifest.get("synthetic") is not True:
        corpus.save_manifest({**manifest, "synthetic": True})
    return corpus


def make_synthetic(root):
    """FX-SYN: the 68-case synthetic corpus at `root`, marked synthetic; returns the Corpus."""
    synthetic.create(root)
    return mark_synthetic(Corpus(root))


def make_nomark(source, destination):
    """FX-NOMARK: a copy of a synthetic corpus whose `corpus.json` has no marker (its cases keep donor `synthetic`)."""
    shutil.copytree(Corpus(source).root, destination, symlinks=True)
    corpus = Corpus(destination)
    manifest = {key: value for key, value in corpus.manifest().items() if key != "synthetic"}
    corpus.save_manifest(manifest)
    return corpus


def documents_by_case():
    """The generated documents of `evals.synthetic.documents()` by their case id (the id write_case derives): the truth lines and layouts."""
    found = {}
    for document in synthetic.documents():
        case_id = hashlib.sha256(("synthetic:" + document["source"] + ":" + "|".join(document["lines"])).encode()).hexdigest()[:16]
        found[case_id] = document
    return found


# --- FX-SUB ---------------------------------------------------------------------------------------------------------------------------------------------------

def sub_ids(corpus):
    """FX-SUB: the ids of five cases chosen by attribute, in this order: one `scan` receipt (photo), one multi-page statement, one `native_pdf` aligned bank
    statement, one `native_pdf` aligned pay stub file with several stubs, one other `native_pdf` non-aligned PDF. The first match in case order.

    The synthetic corpus has no multi-page `scan` (its images are one page each, `evals.synthetic.pages`), so the multi-page statement is the first non-aligned
    multi-page `native_pdf` statement; the contract's multi-page image pages are FX-SC3 and FX-MX (`add_sc3`, `add_mx`)."""
    cases = corpus.cases(("admitted",), "all")

    def first(test):
        for case in cases:
            if test(case):
                return case.id
        raise ValueError("The synthetic corpus has no case of the kind FX-SUB needs.")

    scan = first(lambda case: case.info.source_kind == "scan" and case.info.document_type == "receipt")
    multi = first(lambda case: case.info.source_kind == "native_pdf" and "aligned" not in case.info.tags and case.info.pages > 1
                  and case.info.document_type in ("bank_statement", "credit_card_statement"))
    return [
        scan,
        multi,
        first(lambda case: case.info.source_kind == "native_pdf" and "aligned" in case.info.tags and case.info.document_type == "bank_statement"),
        first(lambda case: case.info.source_kind == "native_pdf" and "aligned" in case.info.tags and case.info.document_type == "paystub"
              and (case.folder / "stubs.json").is_file() and len(case.stubs()) > 1),
        first(lambda case: case.info.source_kind == "native_pdf" and "aligned" not in case.info.tags and case.id != multi),
    ]


def copy_case(source_corpus, case_id, destination_corpus):
    """Copy one case folder (every file) into another corpus under the same donor and id; returns the destination folder."""
    case = source_corpus.case(case_id)
    folder = destination_corpus.case_folder(case.info.donor, case_id)
    shutil.copytree(case.folder, folder, symlinks=True)
    return folder


def make_sub(source, destination, ids=None):
    """A marked corpus at `destination` holding only the FX-SUB cases of `source` (or `ids`); returns the Corpus."""
    source = Corpus(source)
    wanted = ids or sub_ids(source)
    target = Corpus.create(destination)
    for case_id in wanted:
        copy_case(source, case_id, target)
    return mark_synthetic(target)


# --- Hand-added cases: FX-REG, FX-MX, FX-SC3 ------------------------------------------------------------------------------------------------------------------

def add_case(corpus, name, write_original, template_id, *, suffix, source_kind, pages):
    """One hand-made case added to `corpus`: its original written by `write_original(path)`, the answers, document type and split of the case `template_id`
    (any case of the corpus). The id is derived from `name`, so it is stable. Returns the new case id."""
    template = corpus.case(template_id)
    case_id = hashlib.sha256(f"stage-replay-fixture:{name}".encode()).hexdigest()[:16]
    folder = corpus.case_folder("synthetic", case_id)
    folder.mkdir(parents=True, exist_ok=True)
    write_original(folder / f"original.{suffix}")
    shutil.copyfile(template.folder / "answers.json", folder / "answers.json")
    info = CaseInfo(case_id=case_id, donor="synthetic", bundle_id="synthetic", document_type=template.info.document_type, source_kind=source_kind,
                    pages=pages, redacted=False, home_currency="USD", status="admitted", split="test", tags=[], added_at="2026-01-01T00:00:00Z")
    write_json(folder / "case.json", info.model_dump())
    return case_id


def first_receipt(corpus):
    return next(case.id for case in corpus.cases(("admitted",), "all") if case.info.document_type == "receipt")


def first_statement(corpus):
    return next(case.id for case in corpus.cases(("admitted",), "all") if case.info.document_type == "bank_statement")


def add_regions(corpus):
    """FX-REG: a photo of two receipts on a dark background (`write_rg1`, as tests/test_reading_stages.py builds rg1.png), one stub vision reply per region
    (`rg1_replies()`, call order). Returns the case id."""
    return add_case(corpus, "reg", rsf.write_rg1, first_receipt(corpus), suffix="png", source_kind="scan", pages=1)


def add_mx(corpus):
    """FX-MX: a PDF with a text page and a scanned page (`write_mx1`); its one vision reply is `mx1_reply()` (a v7-lines reply). Returns the case id."""
    return add_case(corpus, "mx", rsf.write_mx1, first_statement(corpus), suffix="pdf", source_kind="native_pdf", pages=2)


def add_sc3(corpus):
    """FX-SC3: an all-scanned PDF of three pages (`write_sc3`; page 1 scanned). Its replies are `sc3_valid_replies()`, not `sc3_replies()`, whose page 3 is
    R-BAD on purpose (tests/reading_stages_fixtures.py) and would publish no reading. Returns the case id."""
    return add_case(corpus, "sc3", rsf.write_sc3, first_statement(corpus), suffix="pdf", source_kind="image_pdf", pages=3)


def sc3_valid_replies():
    """Three valid stub replies for FX-SC3, one per page: `valid_reply("SC3-P<n>", ["Row <n> <n>.00"])`."""
    return [rsf.valid_reply(f"SC3-P{number}", [f"Row {number} {number}.00"]) for number in (1, 2, 3)]


def rg1_replies():
    return rsf.rg1_replies()


def mx1_reply():
    return rsf.mx1_reply()


def cap_f_cases(corpus):
    """FX-CAP-F's case ids (P9.3): FX-SUB, FX-REG, FX-MX and FX-SC3 added to `corpus`; returns (sub, reg, mx, sc3) with sub a list."""
    return sub_ids(corpus), add_regions(corpus), add_mx(corpus), add_sc3(corpus)


# --- FX-PDF-E (P-E) -------------------------------------------------------------------------------------------------------------------------------------------

def make_pdf_e(corpus, source_id=None):
    """FX-PDF-E: a copy of one aligned text-PDF case (default: the first aligned bank statement) in `corpus`, whose `original.pdf` is rewritten by
    `evals.synthetic.write_layout_pdf` without one item: the item of a single-item line of page 1 (never the first line), so that line is absent from the
    PDF's text. Its `truth.json` (when the source has one) is copied untouched and keeps the line. Returns (case id, the printed line that is gone)."""
    source_id = source_id or next(case.id for case in corpus.cases(("admitted",), "all")
                                  if case.info.source_kind == "native_pdf" and "aligned" in case.info.tags and case.info.document_type == "bank_statement")
    source = corpus.case(source_id)
    document = documents_by_case()[source_id]
    pages = copy.deepcopy(document["layout"])
    by_height = {}
    for x, y, text in pages[0]["items"]:
        by_height.setdefault(y, []).append((x, y, text))
    singles = [items[0] for items in by_height.values() if len(items) == 1]
    dropped = singles[1] if len(singles) > 1 else singles[0]  # Never the first line, which a reader keeps as the page's heading.
    pages[0]["items"] = [item for item in pages[0]["items"] if tuple(item) != tuple(dropped)]
    case_id = hashlib.sha256(f"stage-replay-fixture:pdf-e:{source_id}".encode()).hexdigest()[:16]
    folder = corpus.case_folder(source.info.donor, case_id)
    shutil.copytree(source.folder, folder, symlinks=True)
    synthetic.write_layout_pdf(pages, folder / "original.pdf")
    info = source.info.model_copy(update={"case_id": case_id})
    write_json(folder / "case.json", info.model_dump())
    return case_id, dropped[2]


# --- FX-DON ---------------------------------------------------------------------------------------------------------------------------------------------------

class FixedSplit:
    """An rng for `intake.add` whose `random()` returns the given values in turn: below the test share the case is a test case, else a dev case."""

    def __init__(self, *values):
        self.values = list(values)

    def random(self):
        return self.values.pop(0)


def donation_bundle_of(work, local_model, name, merchant, donor):
    """One donation bundle (a zip path) of one receipt read and confirmed in a synthetic library under `work`, exported for `donor`
    (as tests/test_evals.py `labelled_bundle` builds one)."""
    from donation_fixtures import confirm, record_receipt
    from home_manager.app.manager import Manager
    from home_manager.library.scanner import ScanLimits
    work = Path(work)
    manager = Manager(work / f"control-{donor}", ScanLimits(stability_seconds=0))
    try:
        manager.configure(str(work / f"managed-{donor}"))
        built = record_receipt(manager, local_model, name=name, merchant=merchant)
        confirm(manager, "receipt", built["record_id"])
        check = manager.donations().donate("receipt", built["record_id"])
        exported = manager.donations().export([check["id"]], donor=donor)
        path = work / f"{donor}-{exported['name']}"
        path.write_bytes(manager.donations().bundle_file(exported["name"]).read_bytes())
        return path
    finally:
        manager.close()


def make_donated(root, work, local_model):
    """FX-DON: an unmarked donated-style corpus at `root`: `intake init`, two bundles for `donor-a` (test split) and `donor-b` (dev split), both admitted.
    `work` is a scratch folder for the libraries the bundles come from. Returns the Corpus. Case ids are random (the app makes them), so tests and the
    baseline compare through `strip.mask_ids`."""
    corpus = Corpus.create(root)
    for donor, merchant, draw in (("donor-a", "ALPHA CAFE", 0.0), ("donor-b", "BETA CAFE", 0.99)):
        bundle = donation_bundle_of(work, local_model, f"{donor}.png", merchant, donor)
        for case_id in intake.add(corpus, bundle, donor=donor, rng=FixedSplit(draw)):
            intake.admit(corpus, case_id)
    return corpus


# --- FX-STUB --------------------------------------------------------------------------------------------------------------------------------------------------

def truth_lines(case_id):
    """The printed lines of a synthetic case (FX-TRUTH before `truth.json` exists: derived from `evals.synthetic.documents()`)."""
    return list(documents_by_case()[case_id]["lines"])


def vision_reply(case_id, lines=None):
    """A v7-lines vision reply holding the case's truth lines (or `lines`)."""
    return vision_answer(list(lines) if lines is not None else truth_lines(case_id))


def spans_reply(case_id, lines=None, height=20):
    """A spans reply with known boxes: line i is at [10, 10 + i * height, 990, 10 + (i + 1) * height] (coordinates of the reader frame)."""
    lines = list(lines) if lines is not None else truth_lines(case_id)
    return spans_answer([(text, [10, 10 + index * height, 990, 10 + (index + 1) * height]) for index, text in enumerate(lines)])


def photo_cases(corpus, case_ids=None):
    """The image cases (not native PDFs) of `corpus` in run order, restricted to `case_ids` when given."""
    wanted = set(case_ids) if case_ids else None
    return [case for case in corpus.cases(("admitted",), "all") if case.info.source_kind != "native_pdf" and (wanted is None or case.id in wanted)]


def stub_outputs(corpus, case_ids=None, repeat=1):
    """Ordered vision replies for a run over the photo cases of `corpus` (one single-page image per case, `repeat` times); synthetic cases only."""
    return [vision_reply(case.id) for _ in range(repeat) for case in photo_cases(corpus, case_ids)]


def reasoning_outputs(summary):
    """The ordered replies of one receipt through the app's reasoning (tests/test_evals.py `scripted` without its vision reply). `summary` is
    `test_extraction.receipt_summary(...)`."""
    from test_donations import DESCRIBE
    from test_extraction import classification, identity, receipt_items
    return [classification(), summary, identity(), receipt_items(), DESCRIBE, {"rewards": []}]


def donated_outputs(summary=None):
    """FX-STUB for FX-DON's one test case: its vision reply and the reasoning replies (tests/test_evals.py `scripted`)."""
    from test_extraction import RECEIPT, receipt_summary
    return [vision_answer("\n".join(RECEIPT)), *reasoning_outputs(summary or receipt_summary())]


def config_for(local_model, name="synthetic", vision="synthetic-vision", reasoning="synthetic-reasoning"):
    """A run config for the stub server (as tests/test_evals.py `config_for`)."""
    return {"base_url": local_model["config"].base_url, "timeout_seconds": 60, "candidates": [{"name": name, "vision": vision, "reasoning": reasoning}]}


# --- recording_model ------------------------------------------------------------------------------------------------------------------------------------------

@contextmanager
def recording_model():
    """`local_model` (tests/model_server.py `start_model_server`, untouched) that also keeps the raw bytes of every POST body before `json.loads`
    (FR-01 "byte for byte"): `state["raw_requests"]` is a list of (path, bytes) in arrival order, one per POST, next to `state["requests"]`.

    The server class `model_server.ModelServer` is replaced for the duration of `start_model_server` by one that wraps the handler: its `do_POST` reads the
    body itself, keeps the bytes and gives the original handler an in-memory file holding them. The handler is otherwise the original."""
    log = []
    real = model_server.ModelServer

    class Recording(real):
        def __init__(self, address, handler):
            class Keeping(handler):
                def do_POST(self):
                    raw = self.rfile.read(int(self.headers["Content-Length"]))
                    log.append((self.path, raw))
                    self.rfile = io.BytesIO(raw)
                    super().do_POST()

            super().__init__(address, Keeping)

    model_server.ModelServer = Recording
    try:
        state, stop = start_model_server()
    finally:
        model_server.ModelServer = real
    state["raw_requests"] = log
    try:
        yield state
    finally:
        stop()
