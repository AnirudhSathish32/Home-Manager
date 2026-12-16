"""Synthetic fixtures of specs/donate-raw-replies (test-contract.md "Fixtures", "Shared checks", "Characterization first"; plan SL-01).

What is here:
- FX-MARK: reply-only markers `ZQX-RAW-DON-<case>-<n>`, each in a shadowed key of a stub vision reply, so it is in the reply bytes and in no parsed line, record or database value.
- FX-LIB and the recorded readings: `library`, `record_marked` and the named fixtures FX-PH, FX-PH-ROT, FX-RS, FX-MX, FX-SC2, FX-TXT, FX-HUGE.
- Checks and exports: `hand_check`, `built_check`, `export_zip`.
- Shared checks: `read_zip` (C-ZIP), `leaks` (C-NOMARK), `database_leaks` (C-DB), `tree` (C-TREE), `same_as` (C-SAME).
- FX-BUNDLE (`rewrite_bundle`) and FX-CORPUS (`make_corpus`), for the intake and eval tests.
- CH-1 – CH-7: `capture_ch(dest)` writes the characterization files of today's behaviour into tests/donate_raw_replies_data/. It runs once, on HEAD, before any
  `src/` or `evals/` change of the feature, and refuses to overwrite a file or to run when `src/` or `evals/` differs from HEAD. The loaders (`ch_*`) read the committed files.

Nothing here reads application behaviour to decide an expected value: every value is built from the committed data or the stubs. Synthetic data only: nothing under the
user's library or the donated corpus is read, and every library and corpus is in a temporary folder.
"""

import contextlib
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
from unittest import mock
import zipfile

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
for _entry in (ROOT / "src", ROOT, ROOT / "tests"):  # `python -I` drops the working folder and PYTHONPATH; pytest gets the same from `pythonpath` in pyproject.toml.
    if str(_entry) not in sys.path:
        sys.path.insert(0, str(_entry))

import donation_fixtures as df  # noqa: E402
from evals import intake, report  # noqa: E402
from evals.corpus import Corpus  # noqa: E402
from home_manager.app.manager import Manager  # noqa: E402
from home_manager.library.scanner import ScanLimits  # noqa: E402
from model_server import start_model_server  # noqa: E402
import reading_stages_fixtures as rsf  # noqa: E402
from test_pdf import make_pdf  # noqa: E402

DATA = Path(__file__).resolve().parent / "donate_raw_replies_data"
INDEX_HTML = ROOT / "src" / "home_manager" / "app" / "static" / "index.html"
MARK = "ZQX-RAW-DON-"


# --- FX-MARK: reply-only markers -------------------------------------------------------------------------------------------------------------------------------

def marker(case, n=1):
    """The marker of a case's n-th reply: `ZQX-RAW-DON-<case>-<n>`."""
    return f"{MARK}{case}-{n}"


def marked_reply(case, texts, n=1, indents=None, tables=None):
    """A valid main-shape vision reply of `texts` whose shadowed leading `"lines"` key holds the marker (it is in the reply bytes, not in the reading)."""
    indents = [0] * len(texts) if indents is None else indents
    real = json.dumps([{"text": text, "indent": indent} for text, indent in zip(texts, indents)])
    return "{" + rsf.shadow(marker(case, n)) + ', "lines": ' + real + ', "tables": ' + json.dumps([] if tables is None else tables) + "}"


def marked_rescue(case, texts, n=1, indents=None):
    """The document_text_fallback shape `{"lines": [...]}` with the same shadowed marker."""
    indents = [0] * len(texts) if indents is None else indents
    real = json.dumps([{"text": text, "indent": indent} for text, indent in zip(texts, indents)])
    return "{" + rsf.shadow(marker(case, n)) + ', "lines": ' + real + "}"


def huge_reply(case, texts, size=rsf.HUGE_BYTES):
    """A marked reply of exactly `size` UTF-8 bytes (insignificant whitespace after the first brace); 1,048,577 is the first size the keeper refuses."""
    return rsf.padded(marked_reply(case, texts), size)


# --- Libraries, readings, checks, exports ---------------------------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def library(root, model):
    """FX-LIB: a synthetic library on `root` (`control` and `managed` folders) with the model double `model` set as vision and reasoning model: (manager)."""
    manager = Manager(Path(root) / "control", ScanLimits(stability_seconds=0))
    try:
        manager.configure(str(Path(root) / "managed"))
        df._models(manager, model)
        yield manager
    finally:
        manager.close()


def parse_run_of(manager, record_id, table="receipts"):
    """The parse run a record was read from: record -> extraction run -> parse run."""
    with manager.store.connection() as db:
        row = db.execute(f"SELECT e.parse_run_id FROM {table} r JOIN extraction_runs e ON e.id=r.extraction_run_id WHERE r.id=?", (record_id,)).fetchone()
    return row[0]


def run_folder(manager, parse_run_id):
    return manager.store.root / "extracted" / parse_run_id


def settle(manager):
    manager.future.result(timeout=60)


def record_marked(manager, model, form="scan", *, case, replies=None, rotation=0, pages=None, name=None, merchant="CORNER DELI", chunked=False):
    """Record a receipt whose vision stub answers the given marked replies, in call order: `df.record_receipt` with its one reading step replaced.

    `form` is one of `donation_fixtures.FORMS`. `replies` are the raw vision reply strings (default: one `marked_reply(case, <the receipt's lines>)`; a text PDF makes no
    vision call). `pages` draws a PDF of `"text"` and `None` (scanned) pages instead of the form's own. `rotation` reads the image clockwise-rotated by that many degrees
    (the document is captured without reading, then read with that option and Recorded), as the receipt service stores it in `options_json`.
    `chunked` says `model` is a `chunked_model` (FX-HUGE), which has no `by_schema`: Record's replies are then given in call order after the vision replies.
    Returns `record_receipt`'s `{doc_id, record_id, outputs}` plus `parse_run_id` and `folder` (the run folder) and `lines`."""
    seen = {}

    def read(manager_, model_, file_name, lines, outputs, form_):
        seen["lines"] = lines
        scripted = list(replies) if replies is not None else [marked_reply(case, lines)]
        reasoning = [json.dumps(output) for output in outputs]
        if pages is not None:
            make_pdf(manager_.store.library.inbox / file_name, ["\n".join(lines) if page == "text" else None for page in pages])
            by_vision = any(page != "text" for page in pages)
        else:
            by_vision = None
        if rotation:
            return _read_rotated(manager_, model_, file_name, lines, scripted, reasoning, form_, rotation)
        return _read_and_record(manager_, model_, file_name, lines, scripted, reasoning, form_, by_vision, drawn=pages is not None, chunked=chunked)

    kind = form if pages is None else ("native_pdf" if "text" in pages else "image_pdf")
    with mock.patch.object(df, "_record_file", read):
        found = df.record_receipt(manager, model, name=name or f"{case.lower()}.png", merchant=merchant, form=kind)
    found["lines"] = seen["lines"]
    found["parse_run_id"] = parse_run_of(manager, found["record_id"])
    found["folder"] = run_folder(manager, found["parse_run_id"])
    return found


def _document_id(manager, name):
    return next(doc["id"] for doc in manager.store.documents()["items"] if doc["relative_path"].replace("\\", "/").rsplit("/", 1)[-1] == name)


def _read_and_record(manager, model, name, lines, scripted, reasoning, form, by_vision, drawn, chunked):
    """`donation_fixtures._record_file` with the vision replies raw: capture the document, which reads and Records it in one go."""
    if not drawn:
        by_vision = df.draw(manager.store.library.inbox / name, lines, form)
    model["raw_outputs"] = list(scripted if by_vision else [])
    if chunked:
        model["raw_outputs"] += reasoning
    else:
        reasoning_by(model, reasoning)
    manager.start_inbox()
    settle(manager)
    assert not model["raw_outputs"], "every scripted vision reply was asked for"
    model.pop("by_schema", None)
    return _document_id(manager, name)


def _read_rotated(manager, model, name, lines, scripted, reasoning, form, rotation):
    """Capture without reading (automatic filing off), read once with `rotation`, then Record that reading; the document stays in the Inbox."""
    assert form in ("scan", "phone_photo", "app_scan", "screenshot"), "a rotation applies to an image"
    original = model["config"]
    manager.configure_vision(original.model_copy(update={"organize_after_scan": False}))
    try:
        path = manager.store.library.inbox / name
        df.draw(path, lines, form)
        with Image.open(path) as upright:  # lying on its side, so that reading it 90 degrees clockwise stands it up again (and it is read whole, as FX-PH is)
            sideways = upright.convert("RGB").rotate(360 - rotation, expand=True)
        sideways.save(path, format="JPEG" if path.suffix == ".jpg" else "PNG")
        manager.start_inbox()
        settle(manager)
        doc_id = _document_id(manager, name)
        model["raw_outputs"] = list(scripted)
        parse = manager.start_receipt(doc_id, rotation=rotation)
        settle(manager)
        reasoning_by(model, reasoning)
        manager.start_extraction(doc_id, parse["run_id"])
        settle(manager)
        model.pop("by_schema", None)
    finally:
        manager.configure_vision(original)
    return doc_id


REASONING_SCHEMAS = ("Classification", "ReceiptSummary", "ReceiptIdentity", "Items", "PurchaseDescription", "Rewards")  # the order of record_receipt's `outputs`


def reasoning_by(model, reasoning):
    """Give Record's replies by schema name, not in call order: how many requests a reading takes depends on its pages (a PDF or a reading made apart from the capture also asks
    which lines start a receipt), and a reply handed to the wrong request would shift every later one. Vision requests have no entry here, so they still take `raw_outputs`.
    Not for `chunked_model`, which has no `by_schema`."""
    model["by_schema"] = {name: [json.loads(reply)] * 4 for name, reply in zip(REASONING_SCHEMAS, reasoning)}
    model["by_schema"]["ReceiptStarts"] = [{"starts": []}] * 4


def fx_ph(manager, model, case="PH", **extra):
    """FX-PH: a receipt photo read on the first try with the marker `<case>-1`; recorded and verified automatically."""
    return record_marked(manager, model, "scan", case=case, **extra)


def fx_ph_rot(manager, model, case="PHR", rotation=90, **extra):
    """FX-PH-ROT: FX-PH read with `clockwise_rotation` 90."""
    return record_marked(manager, model, "scan", case=case, rotation=rotation, **extra)


def fx_rs(manager, model, case="RS", **extra):
    """FX-RS: the first reply is invalid (R-BAD), the rescue is valid (marker `<case>-1`): only `raw-reply-page-1-rescue.txt` is kept."""
    lines = _receipt_lines(extra.get("merchant", "CORNER DELI"))
    return record_marked(manager, model, "scan", case=case, replies=[rsf.BAD_REPLY, marked_rescue(case, lines)], **extra)


def fx_mx(manager, model, case="MX", **extra):
    """FX-MX: a mixed PDF. Page 1 has a text layer (the receipt's lines); page 2 is scanned and read by the stub (marker `<case>-1`)."""
    return record_marked(manager, model, "native_pdf", case=case, pages=("text", None), replies=[marked_reply(case, ["Scanned note 12.00"])], **extra)


def fx_sc2(manager, model, case="S", **extra):
    """FX-SC2: a two-page scanned PDF, both pages read by the stub (markers `<case>1-1` and `<case>2-1`). Page 1 holds the receipt's lines."""
    lines = _receipt_lines(extra.get("merchant", "CORNER DELI"))
    return record_marked(manager, model, "image_pdf", case=case, pages=(None, None),
                         replies=[marked_reply(f"{case}1", lines), marked_reply(f"{case}2", ["Second page note 1.00"])], **extra)


def fx_txt(manager, model, case="TXT", **extra):
    """FX-TXT: a native text-layer PDF receipt. No vision call is made, so no reply is kept."""
    return record_marked(manager, model, "native_pdf", case=case, replies=[], **extra)


def fx_huge(manager, model, case="HUGE", **extra):
    """FX-HUGE: a photo whose vision reply is 1,048,577 bytes, which the keeper refuses (`missing`/`too_large`). `model` must be a `chunked_model`: a reply over about
    64 KiB cannot pass `local_model`."""
    lines = _receipt_lines(extra.get("merchant", "CORNER DELI"))
    return record_marked(manager, model, "scan", case=case, replies=[huge_reply(case, lines)], chunked=True, **extra)


def _receipt_lines(merchant, subtotal="11.50", tax="0.99", total="12.49", items=df.ITEMS):
    """The lines `donation_fixtures.record_receipt` prints on a receipt."""
    return [merchant, "2026-09-22", "USD", f"Subtotal {subtotal}", f"Tax {tax}", f"Total {total}", *[f"{description} 1 @ {price} {price}" for description, price in items]]


def hand_check(manager, record_id, redactions=None, merchant="CORNER DELI"):
    """A check made by hand and finished, as the Donate page leaves one: its id. `redactions` are boxes `{"page","x","y","w","h"}` saved with it."""
    donations = manager.donations()
    check = donations.start("receipt", record_id)
    donations.save(check["id"], {"merchant": {"text": merchant, "state": "correct"}}, redactions=redactions, finish=True)
    donations.get(check["id"], opened=True)
    return check["id"]


def built_check(manager, record_id):
    """A finished check built from the record's review (`Donations.donate`): its id."""
    return manager.donations().donate("receipt", record_id)["id"]


def export_zip(manager, check_ids, donor="d07"):
    """Export finished checks: (the export's return value, the zip's path)."""
    exported = manager.donations().export(list(check_ids), donor=donor)
    return exported, manager.donations().bundle_file(exported["name"])


# --- Shared checks ------------------------------------------------------------------------------------------------------------------------------------------

class Bundle:
    """C-ZIP: a donation zip opened. `members` maps each member name to its bytes, `manifest` is the parsed manifest.json."""

    def __init__(self, members):
        self.members = members
        self.manifest = json.loads(members["manifest.json"])

    @property
    def names(self):
        return sorted(self.members)

    def case(self, index=0):
        return self.manifest["cases"][index]

    def files(self, index=0):
        """The case's members, by the name below `cases/<case_id>/`."""
        prefix = f"cases/{self.case(index)['case_id']}/"
        return {name[len(prefix):]: data for name, data in self.members.items() if name.startswith(prefix)}


def read_zip(path):
    """C-ZIP: {member: bytes} and the manifest of the zip at `path`."""
    with zipfile.ZipFile(path) as zipped:
        assert zipped.testzip() is None
        return Bundle({name: zipped.read(name) for name in zipped.namelist()})


def leaks(data, markers=None):
    """C-NOMARK: the markers found in `data` (bytes, text or a nested structure of them), each searched as UTF-8 bytes and in its JSON-escaped form. `markers` defaults to
    any `ZQX-RAW-DON-` marker, found by pattern; pass the exact ones to allow the others."""
    if isinstance(data, (dict, list, tuple)):
        data = json.dumps(data, default=lambda value: value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value))
    raw = data if isinstance(data, bytes) else str(data).encode("utf-8")
    pattern = re.compile(rb"ZQX-RAW-DON-[A-Za-z0-9-]+")
    found = set(match.decode() for match in pattern.findall(raw))
    if markers is not None:
        found = {item for item in (set(markers) | found) if item.encode("utf-8") in raw or json.dumps(item)[1:-1].encode("utf-8") in raw}
        found &= set(markers)
    return sorted(found)


def tree_leaks(root, markers=None):
    """C-NOMARK over every file under `root`: {relative path: markers found}, only for files holding one."""
    found = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            hits = leaks(path.read_bytes(), markers)
            if hits:
                found[path.relative_to(root).as_posix()] = hits
    return found


def database_values(path):
    """Every TEXT and BLOB value of every ordinary table of the database file `path`, as text, by table (`tests/test_reading_stages_retention.py database_values`)."""
    from test_reading_stages_retention import database_values as values
    return values(path)


def database_leaks(manager, markers=None):
    """C-DB: {table: markers} for every table of the library database holding a marker. Empty means the database is clean."""
    return {table: hits for table, text in database_values(manager.store.db_path).items() if (hits := leaks(text, markers))}


def tree(root):
    """C-TREE: a sorted list of `[relative path, sha256]` of every file under `root`; "nothing was written" is this list before equal to this list after."""
    root = Path(root)
    return [[path.relative_to(root).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()] for path in sorted(root.rglob("*")) if path.is_file()]


def same_as(bundle, reference, index=0, ref_index=0):
    """C-SAME: the case's `original.*`, `answers.json` and `proposal.json` and its manifest entry (without `raw_replies` and `case_id`) equal the reference's: the
    list of differences, empty when the case is exactly as without the feature."""
    here, there = bundle.files(index), reference.files(ref_index)
    differences = []
    for name in sorted({*here, *there}):
        if (name.startswith("original.") or name in ("answers.json", "proposal.json")) and here.get(name) != there.get(name):
            differences.append(name)

    def entry(source, position):
        case = dict(source.case(position))
        for key in ("raw_replies", "case_id"):
            case.pop(key, None)
        case["original"] = re.sub(r"^cases/[^/]+/", "", case["original"])
        return case
    if entry(bundle, index) != entry(reference, ref_index):
        differences.append("manifest entry")
    return differences


# --- FX-BUNDLE and FX-CORPUS ----------------------------------------------------------------------------------------------------------------------------------

def rewrite_bundle(source, destination, *, manifest=None, change=None, drop=(), add=None, rename=None):
    """FX-BUNDLE: copy the zip `source` to `destination`, changing one thing. `manifest(dict)` edits the parsed manifest in place (or returns a new dict); `change`
    maps a member name to its new bytes (or a function of the old bytes); `drop` removes members; `add` adds `{name: bytes}`; `rename` maps old to new member names.
    Members keep their order; the manifest is written last, as the export does. Returns `destination`."""
    original = read_zip(source)
    members = dict(original.members)
    parsed = json.loads(members.pop("manifest.json"))
    edited = manifest(parsed) if manifest else None
    parsed = parsed if edited is None else edited
    for name, new in (change or {}).items():
        members[name] = new(members[name]) if callable(new) else new
    for name in drop:
        members.pop(name)
    members = {(rename or {}).get(name, name): data for name, data in members.items()}
    members.update(add or {})
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as out:
        for name, data in members.items():
            out.writestr(name, data)
        out.writestr("manifest.json", json.dumps(parsed, indent=2))
    return Path(destination)


class AlwaysTest(random.Random):
    """The rng `tests/test_evals.py` uses so `intake.add` puts every case in the test split."""

    def random(self):
        return 0.0


def make_corpus(root, bundles, admit=True):
    """FX-CORPUS: a non-synthetic corpus at `root` made by `intake.add` of each `(zip path, donor)`, every case admitted: (corpus, {donor: [case ids]})."""
    corpus = Corpus.create(Path(root))
    cases = {}
    for path, donor in bundles:
        ids = intake.add(corpus, path, donor, rng=AlwaysTest())
        cases.setdefault(donor, []).extend(ids)
        if admit:
            for case_id in ids:
                intake.admit(corpus, case_id)
    return corpus, cases


# --- CH-1 – CH-7: today's behaviour, captured once ------------------------------------------------------------------------------------------------------------

CH_FILES = ("pre-feature.zip", "pre-feature.json", "ch2-schema.json", "ch3-donate-panel.json", "ch4-check-folder.json", "ch5-case.json", "ch7-allowed-keys.json")
MASK = "<masked>"
BOX = [{"page": 1, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}]


def ch_path(name):
    return DATA / name


def ch_json(name):
    """A committed CH file, parsed."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def masked_manifest(manifest):
    """CH-1's manifest with `bundle_id`, `created_at` and every `case_id` masked (the case id is also masked inside each `original` path)."""
    out = dict(manifest, bundle_id=MASK, created_at=MASK)
    out["cases"] = []
    for case in manifest["cases"]:
        case_id = case["case_id"]
        out["cases"].append({key: (MASK if key == "case_id" else value.replace(case_id, MASK) if isinstance(value, str) else value) for key, value in case.items()})
    return out


def masked_members(manifest, names):
    """The sorted member names with each case id replaced by the mask."""
    ids = [case["case_id"] for case in manifest["cases"]]
    out = []
    for name in names:
        for case_id in ids:
            name = name.replace(case_id, MASK)
        out.append(name)
    return sorted(out)


def schema_of(manager):
    """CH-2: the `sql` of every `sqlite_master` entry that has one, sorted."""
    with manager.store.connection() as db:
        return sorted(row[0] for row in db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"))


class PanelInventory(HTMLParser):
    """CH-3: the ids and the interactive elements inside `#donate-panel` of index.html."""
    INTERACTIVE = ("button", "input", "select", "textarea", "a")
    VOID = {"input", "br", "img", "hr", "meta", "link", "source", "wbr", "area", "base", "col", "embed", "param", "track"}

    def __init__(self):
        super().__init__()
        self.depth, self.inside = 0, False
        self.ids, self.controls = [], []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if not self.inside and attributes.get("id") == "donate-panel":
            self.inside, self.depth = True, 0
        if self.inside:
            if "id" in attributes:
                self.ids.append(attributes["id"])
            if tag in self.INTERACTIVE:
                self.controls.append([tag, attributes.get("id"), attributes.get("type")])
            if tag not in self.VOID:
                self.depth += 1

    def handle_endtag(self, tag):
        if self.inside and tag not in self.VOID:
            self.depth -= 1
            if self.depth == 0:
                self.inside = False


def panel_inventory(path=INDEX_HTML):
    """CH-3: `{"ids": sorted ids, "controls": sorted [tag, id, type]}` of everything inside `#donate-panel`."""
    parser = PanelInventory()
    parser.feed(Path(path).read_text(encoding="utf-8"))
    parser.close()
    assert parser.ids, "#donate-panel was not found"
    return {"ids": sorted(parser.ids), "controls": sorted(parser.controls, key=lambda item: [str(part) for part in item])}


def check_folder_files(manager, check_id):
    """CH-4: the sorted relative file list of `Donations/checks/<id>/`."""
    folder = manager.store.root / "Donations" / "checks" / str(check_id)
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


def premise_unchanged():
    """The first slice runs before any `src/` or `evals/` change: refuse when either differs from HEAD (the human decides, no value is edited)."""
    done = subprocess.run(["git", "-C", str(ROOT), "diff", "--quiet", "HEAD", "--", "src", "evals"], capture_output=True)
    if done.returncode != 0:
        raise RuntimeError("src/ or evals/ differs from HEAD: the characterization must be captured on unchanged code; stop and ask.")


def capture_ch(dest=None):
    """Write CH-1 – CH-7 from today's code into `dest` (default tests/donate_raw_replies_data/). Refuses to overwrite and refuses when `src/` or `evals/` differs from HEAD.

    One synthetic library in a temporary folder with the loopback model double: FX-PH exported (donor d07) is CH-1, a second FX-PH checked with one box and exported is
    the CH-4 box variant; `Corpus.create` + `intake.add` of CH-1 gives CH-5."""
    dest = Path(dest) if dest else DATA
    for name in CH_FILES:
        if (dest / name).exists():
            raise FileExistsError(f"{dest / name} exists: the characterization is captured once and never regenerated")
    premise_unchanged()
    state, stop = start_model_server()
    try:
        with tempfile.TemporaryDirectory(prefix="hm-donate-raw-ch-") as temporary:
            temporary = Path(temporary)
            with library(temporary / "lib", state) as manager:
                plain = fx_ph(manager, state, case="CH", name="ch-plain.png", merchant="CH PLAIN")
                boxed = fx_ph(manager, state, case="CHB", name="ch-boxed.png", merchant="CH BOXED")
                first = hand_check(manager, plain["record_id"], merchant="CH PLAIN")
                second = hand_check(manager, boxed["record_id"], redactions=BOX, merchant="CH BOXED")
                exported, zipped = export_zip(manager, [first], donor="d07")
                bundle = read_zip(zipped)
                folders = {"without_box": check_folder_files(manager, first)}
                export_zip(manager, [second], donor="d07")
                folders["with_box"] = check_folder_files(manager, second)
                schema = schema_of(manager)
                keys = sorted(bundle.case())
                result = {
                    "pre-feature.json": {"note": "today's export of FX-PH, donor d07: sorted members and the manifest with bundle_id, created_at and case_id masked (CH-1); "
                                                 "case_keys is CH-6, the sorted keys of a manifest case entry",
                                         "members": masked_members(bundle.manifest, bundle.names), "manifest": masked_manifest(bundle.manifest),
                                         "case_keys": keys},
                    "ch2-schema.json": {"note": "CH-2: the sql of every sqlite_master entry of a library with one check and one export, sorted", "sql": schema},
                    "ch3-donate-panel.json": {"note": "CH-3: ids and interactive elements inside #donate-panel of index.html", **panel_inventory()},
                    "ch4-check-folder.json": {"note": "CH-4: the files under Donations/checks/<id>/ after start, finish and export", **folders},
                }
                shutil.copyfile(zipped, temporary / "pre-feature.zip")
            corpus_root = temporary / "corpus"
            corpus = Corpus.create(corpus_root)
            [case_id] = intake.add(corpus, temporary / "pre-feature.zip", rng=AlwaysTest())
            info = json.loads((corpus.case_folder("d07", case_id) / "case.json").read_text(encoding="utf-8"))
            info["added_at"], info["split"] = MASK, MASK
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                intake.main(["list", str(corpus_root)])
            lines = out.getvalue().splitlines()
            assert len(lines) == 1
            result["ch5-case.json"] = {"note": "CH-5: the case.json today's intake.add writes for pre-feature.zip (added_at and split masked) and today's `intake list` line",
                                       "case_json": info, "list_line": lines[0]}
            result["ch7-allowed-keys.json"] = {"note": "CH-7: sorted evals.report.allowed_keys() at HEAD, for the one-new-key assertion of HD-3", "keys": sorted(report.allowed_keys())}
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(temporary / "pre-feature.zip", dest / "pre-feature.zip")
            for name, value in result.items():
                (dest / name).write_text(json.dumps(value, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    finally:
        stop()
    return dest
