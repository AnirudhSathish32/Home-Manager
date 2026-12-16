"""Kept raw replies and the per-reading stage record (docs/documents.md "Reading documents").

A successful vision attempt's reply is written to the reading's run folder as soon as it parses, before `result.json`. A reading that publishes gets one
stage record beside them. A run that does not publish removes its own files in its own failure handler (`discard`); a crash or a failed removal leaves them for `sweep`, which runs only when a library opens
(OD-7, OD-9: `recover()` removes nothing). Nothing here is shown on any page or in
any API response: `record` and `raw_replies` are for code and tests. Reply text never enters a log line, an error, the record or a status.
"""

from contextlib import contextmanager
from dataclasses import dataclass
import json
import logging
import re
import stat
import threading

from ..core.paths import safe_path, write_atomic
from ..models.vision import READING_FORMATS, VISION_VERSION, active_format
from .format_parsers import FORMAT_PARSERS
from .layout_context import HANDOFF_VERSION, context_tables, evidence_lines
from .page_converters import PDF_CONVERTER_VERSION, pages_of, vision_grids
from .pdf_reader import PDF_VERSION, PDFResult, read_result
from .shared_page import SHARED_PAGE_VERSION
from .table_engine import ENGINES_VERSION
from .vision_tables import embedded_tables

log = logging.getLogger(__name__)

RECORD_SCHEMA = 1
RAW_REPLY_LIMIT = 1024**2  # bytes of one reply, UTF-8 (FR-11: a reply larger than this is `too_large`)
RECORD_FILE = "stage-record.json"
RECORD_LIMIT = 4 * 1024**2
RUN_ID = re.compile(r"[a-f0-9]{32}")
# The only names this module reads or removes, directly inside a run folder; `raw-reply-page-{p}[-region-{r}]-{attempt}.txt`.
REPLY_FILE = re.compile(r"raw-reply-page-\d+(-region-\d+)?-(main|rescue)\.txt")
OWN_FILE = re.compile(rf"(raw-reply-page-\d+(-region-\d+)?-(main|rescue)\.txt|{re.escape(RECORD_FILE)})(\.pending)?")


def reply_name(page, region, attempt):
    return f"raw-reply-page-{page}-region-{region}-{attempt}.txt" if region else f"raw-reply-page-{page}-{attempt}.txt"


@dataclass
class Kept:
    """One kept (or missing) reply: its place, how it was read, what happened to its file, and the reply itself for the record builder's parser check (memory only)."""
    page: int
    region: int | None
    attempt: str
    prompt_version: str
    model_id: str
    status: str
    reason: str | None
    file: str | None
    size: int
    reply: str


class ReplyKeeper:
    """One per run. `keep` is called right after each successful `transcribe`; it never raises (FR-11)."""

    def __init__(self, folder, run_id, model_id):
        self.folder, self.run_id, self.model_id = folder, run_id, model_id
        self.kept: list[Kept] = []

    def keep(self, page, region, reading):
        reply, attempt = reading.reply, reading.attempt
        data = reply.encode("utf-8")
        name = reply_name(page, region, attempt)
        status, reason, file = "kept", None, name
        if len(data) > RAW_REPLY_LIMIT:
            status, reason, file = "missing", "too_large", None
        else:
            try:
                write_atomic(self.folder / name, data)
            except Exception as exc:  # noqa: BLE001 - the reading succeeds without its reply (FR-11)
                status, reason, file = "missing", "write_failed", None
                try:
                    (self.folder / (name + ".pending")).unlink(missing_ok=True)
                except OSError:
                    pass
                log.warning("raw reply not kept run=%s error=%s", self.run_id, type(exc).__name__)
        self.kept.append(Kept(page, region, attempt, READING_FORMATS[active_format()], self.model_id, status, reason, file, len(data), reply))


# --- The record --------------------------------------------------------------------------------------------------------------------------------------------

def _stage(name, status, version=None, **more):
    return {"name": name, "status": status, **({"version": version} if version is not None else {}), **more}


def _tail(shared):
    """`table_engine`, `handoff` and `reasoning` of one page (a `not_run` stage carries no version, OD-1)."""
    engine = (_stage("table_engine", "eligible", ENGINES_VERSION) if shared.eligibility == "eligible"
              else _stage("table_engine", "not_run", reason=shared.eligibility))
    return [engine, _stage("handoff", "ran", HANDOFF_VERSION), _stage("reasoning", "not_run", reason="runs_at_extraction")]


def _pdf_page(shared):
    return {"page": shared.number, "region": None, "path": "pdf",
            "stages": [_stage("pdf_extraction", "ran", PDF_VERSION), _stage("converter", "ran", PDF_CONVERTER_VERSION),
                       _stage("shared_page", "ran", str(SHARED_PAGE_VERSION)), *_tail(shared)]}


def _restored(lines, grids, regions, prefix):
    """The tables of a loaded page as `read_result` restores them (`restore_text_tables`, run on every load): a page with no model tables, read as one region, gets
    the tables its pipe rows make, derived from its own lines. A region's page, and one the parser already gave tables, is left as it is."""
    if grids or regions:
        return grids
    try:
        return vision_grids(embedded_tables(lines, prefix=prefix))
    except ValueError:
        return grids


def _photo_pages(shared, kept, prefix):
    """One entry per kept reply of this page; the parser is run on the kept reply and must give the page's own lines and tables (so `ran` is true). The tables are the
    parser's own, or, as a loaded reading's are, the ones its pipe rows make when the reply gave none."""
    parser, entries, lines, grids = FORMAT_PARSERS["v7-lines"], [], [], []
    for item in kept:
        page = parser(item.reply, attempt=item.attempt, line_prefix=prefix, start=len(lines), page=shared.number, table_start=len(grids) + 1)
        lines += page.lines
        grids += page.tables
        raw = {"status": item.status, **({"reason": item.reason} if item.reason else {}), **({"file": item.file, "bytes": item.size} if item.file else {})}
        entries.append({"page": shared.number, "region": item.region, "path": "photo", "stages": [
            _stage("image_reader", "ran", VISION_VERSION, model_id=item.model_id, prompt_version=item.prompt_version, attempt=item.attempt, raw_reply=raw),
            _stage("format_parser", "ran", parser.VERSION), _stage("shared_page", "ran", str(SHARED_PAGE_VERSION)), *_tail(shared)]})
    grids = _restored(lines, grids, any(item.region is not None for item in kept), prefix[:-len("line-")])
    if [line.model_dump() for line in lines] != [line.model_dump() for line in shared.lines] or [grid.model_dump() for grid in grids] != [grid.model_dump() for grid in shared.tables]:
        raise ValueError("The parsed reply is not the reading.")
    return entries


def build_record(run_id, parser_version, result, keeper):
    shared_pages = pages_of(result)
    evidence_lines(result), context_tables(result)  # the handoff projection runs on the reading
    pages = []
    if isinstance(result, PDFResult):
        for page, shared in zip(result.pages, shared_pages):
            if page.method == "embedded_text":
                pages.append(_pdf_page(shared))
            else:
                pages += _photo_pages(shared, [item for item in keeper.kept if item.page == page.number], f"page-{page.number}-line-")
    else:
        pages += _photo_pages(shared_pages[0], [item for item in keeper.kept if item.page == 1], "line-")
    return {"schema": RECORD_SCHEMA, "run_id": run_id, "parser_version": parser_version, "pages": pages}


def write_record(folder, run_id, parser_version, keeper):
    """Write the run's stage record from its finished `result.json`. A record that cannot be built or written is skipped, never an error of the reading (FR-17); returns whether it was written."""
    try:
        result = read_result(json.loads((folder / "result.json").read_text(encoding="utf-8")))
        write_atomic(folder / RECORD_FILE, json.dumps(build_record(run_id, parser_version, result, keeper), sort_keys=True), limit=RECORD_LIMIT)
        return True
    except Exception as exc:  # noqa: BLE001
        try:
            (folder / (RECORD_FILE + ".pending")).unlink(missing_ok=True)
        except OSError:
            pass
        log.warning("stage record not written run=%s error=%s", run_id, type(exc).__name__)
        return False


# --- Reading them back (FR-15) -----------------------------------------------------------------------------------------------------------------------------

def folder_of(store, run_id):
    if not RUN_ID.fullmatch(run_id):
        raise ValueError("Invalid parsing run ID.")
    return safe_path(store.root / "extracted" / run_id)


def record(store, run_id):
    """The run's stage record, or None for "no stage record": a reading made before this feature, a run that did not publish, a record that could not be written or read."""
    path = folder_of(store, run_id) / RECORD_FILE
    try:
        if not path.is_file():
            return None
        if path.stat().st_size > RECORD_LIMIT:
            raise ValueError("record too large")
        found = json.loads(path.read_bytes())
        if not isinstance(found, dict) or found.get("schema") != RECORD_SCHEMA or found.get("run_id") != run_id:
            raise ValueError("record mismatch")
        return found
    except Exception as exc:  # noqa: BLE001
        log.warning("stage record unreadable run=%s error=%s", run_id, type(exc).__name__)
        return None


def raw_replies(store, run_id):
    """The kept replies the record lists, as `{page, region, attempt, status, bytes}` (`bytes`: the reply file's exact bytes); [] without a record."""
    found = record(store, run_id)
    if found is None:
        return []
    folder, replies = folder_of(store, run_id), []
    for page in found["pages"]:
        for stage in page["stages"]:
            raw = stage.get("raw_reply")
            if stage["name"] != "image_reader" or not raw or raw["status"] != "kept" or not REPLY_FILE.fullmatch(raw.get("file", "")):
                continue
            path = folder / raw["file"]
            if path.is_file():
                replies.append({"page": page["page"], "region": page["region"], "attempt": stage["attempt"], "status": "kept", "bytes": path.read_bytes()})
    return replies


# --- The replies a donation carries (specs/donate-raw-replies FR-02, FR-03, G-1, G-2, G-11) -------------------------------------------------------------------------

PROMPT_VERSION = re.compile(r"[A-Za-z0-9._-]{1,64}")  # what a donation's intake accepts as a reply's prompt version


def read_reply_file(path):
    """The one read of a donated reply's file (every other check of it is a `stat`); a test makes it fail to prove `unreadable`."""
    return path.read_bytes()


@dataclass
class DonatedReply:
    """One reply a donation carries: its place in the document, the attempt it was, the prompt version the record gives, and the file's exact bytes."""
    page: int
    region: int | None
    attempt: str
    prompt_version: str
    data: bytes

    @property
    def name(self):
        """The bundle and capture name: `page-<p>[-region-<r>]-<attempt>.txt`."""
        return f"page-{self.page}-region-{self.region}-{self.attempt}.txt" if self.region else f"page-{self.page}-{self.attempt}.txt"


@dataclass
class Donated:
    """Exactly one of `replies` (every reply of the reading, by page then region) and `reason` (`text_only`, `no_record`, `unreadable` or `incomplete`) is set."""
    replies: list[DonatedReply] | None
    reason: str | None


def _units(result):
    """The (page, region) units the reading was parsed from a vision reply: each region of a photo or a scanned page, or the page whole; an embedded-text PDF page has none."""
    if isinstance(result, PDFResult):
        pages = [page for page in result.pages if page.method != "embedded_text"]
        return [(page.number, region.number if region else None) for page in pages for region in page.regions or [None]]
    return [(1, region.number if region else None) for region in result.regions or [None]]


def _entries(found):
    """The record's `image_reader` stage of each (page, region), and whether any entry was malformed or listed a unit twice (such an entry is skipped, so its unit has none)."""
    entries, odd = {}, False
    for page in found.get("pages") or []:
        stages = page.get("stages") if isinstance(page, dict) else None
        reader = [stage for stage in stages if isinstance(stage, dict) and stage.get("name") == "image_reader"] if isinstance(stages, list) else []
        if not reader:
            continue
        key = (page.get("page"), page.get("region"))
        if type(key[0]) is not int or (key[1] is not None and type(key[1]) is not int) or len(reader) != 1 or key in entries:
            odd = True
            continue
        entries[key] = reader[0]
    return entries, odd


def _unit_reply(folder, unit, stage):
    """One unit's reply: (`DonatedReply`, None), (None, "incomplete") or (None, "unreadable", the error); the file is read only when everything the record says about it holds."""
    raw = stage.get("raw_reply")
    if not isinstance(raw, dict) or raw.get("status") != "kept":
        return None, "incomplete", None
    page, region = unit
    attempt, name, size, version = stage.get("attempt"), raw.get("file"), raw.get("bytes"), stage.get("prompt_version")
    if (attempt not in ("main", "rescue") or not isinstance(name, str) or not REPLY_FILE.fullmatch(name) or name != reply_name(page, region, attempt)
            or type(size) is not int or not 0 <= size <= RAW_REPLY_LIMIT or not isinstance(version, str) or not PROMPT_VERSION.fullmatch(version)):
        return None, "incomplete", None
    path = folder / name
    try:
        info = path.lstat()  # a link is not a regular file
    except FileNotFoundError:
        return None, "incomplete", None
    except OSError as exc:
        return None, "unreadable", exc
    if not stat.S_ISREG(info.st_mode) or info.st_size != size:
        return None, "incomplete", None
    try:
        data = read_reply_file(path)
    except OSError as exc:
        return None, "unreadable", exc
    if len(data) != size:
        return None, "incomplete", None
    try:
        data.decode("utf-8")  # G-1: a reply that is not text is not carried
    except UnicodeDecodeError:
        return None, "incomplete", None
    return DonatedReply(page, region, attempt, version, data), None, None


def donation_replies(store, run_id, result):
    """The replies a donation of this reading carries, or why none (FR-02, FR-03). `result` is the parse run's `result_json` as a dict. It never raises.

    Only a reading every vision page and region of which has a kept reply the record lists, whose file is the right name and size and valid UTF-8, carries replies (all or nothing).
    Otherwise the reason is the first that applies of `text_only` (decided from the reading, so a text PDF with no record is `text_only`), `no_record`, `unreadable` (a read
    error), `incomplete` (G-2). The log line holds the run id and the error's class only, never a path or any text."""
    failure = None
    try:
        units = _units(read_result(result))
        if not units:
            return Donated(None, "text_only")
        found = record(store, run_id)
        if found is None:
            return Donated(None, "no_record")
        folder, (entries, incomplete) = folder_of(store, run_id), _entries(found)
        replies, unreadable = [], False
        incomplete = incomplete or bool(set(entries) - set(units))  # a record that lists a reply the reading has no place for
        for unit in units:  # every unit, so the reason does not depend on which fault comes first
            stage = entries.get(unit)
            reply, reason, error = _unit_reply(folder, unit, stage) if stage is not None else (None, "incomplete", None)
            if reply is not None:
                replies.append(reply)
            elif reason == "unreadable":
                unreadable, failure = True, failure or error
            else:
                incomplete = True
        if unreadable:
            log.warning("raw reply not donated run=%s error=%s", run_id, type(failure).__name__)
            return Donated(None, "unreadable")
        if incomplete:
            return Donated(None, "incomplete")
        return Donated(sorted(replies, key=lambda reply: (reply.page, reply.region or 0)), None)
    except Exception as exc:  # noqa: BLE001 - the donation is made without the reply (FR-03)
        log.warning("raw reply not donated run=%s error=%s", run_id, type(exc).__name__)
        return Donated(None, "unreadable")


# --- Removal (OD-7) ----------------------------------------------------------------------------------------------------------------------------------------

def discard(folder, run_id):
    """Remove the raw-reply files, the stage record and their `.pending` leftovers directly inside the run folder, nothing else. Every file is tried; a failed removal is logged once
    (run id, the first error's class) and left for the next library open. It never raises."""
    failure = None
    try:
        names = [path for path in folder.iterdir() if OWN_FILE.fullmatch(path.name)] if folder.is_dir() else []
    except OSError as exc:
        names, failure = [], exc
    for path in names:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            failure = failure or exc
    if failure is not None:
        log.warning("raw replies not removed run=%s error=%s", run_id, type(failure).__name__)


# --- Runs active in this process, and the library-open sweep (FR-23, FR-24; OD-7, OD-9) -----------------------------------------------------------------------------

class ActiveRuns:
    """The ids of the runs being read by any thread of this process: a set under a lock."""

    def __init__(self):
        self.lock = threading.Lock()
        self.ids: set[str] = set()

    def add(self, run_id):
        with self.lock:
            self.ids.add(run_id)

    def remove(self, run_id):
        with self.lock:
            self.ids.discard(run_id)

    def snapshot(self):
        with self.lock:
            return frozenset(self.ids)


ACTIVE = ActiveRuns()


@contextmanager
def active_run(run_id):
    """`run_id` is active in this process for the block: from the start of `ReceiptService.run` until its handler has finished, on whichever thread runs it."""
    ACTIVE.add(run_id)
    try:
        yield
    finally:
        ACTIVE.remove(run_id)


def sweep(store, active=None):
    """Remove the raw replies and stage record of every `failed`, `cancelled` or `interrupted` run that is not active in this process (`active`: the ids to skip; by default the
    runs active now, looked at again before each removal). Called only when a library opens, after `recover()` (docs/documents.md "Reading documents"); it never touches a `queued`,
    `running`, `succeeded` or `partial` run or any other file, is idempotent, and never raises: a failed removal is logged by `discard` (run id and error class) and retried at the next open."""
    try:
        with store.connection() as db:
            run_ids = [row[0] for row in db.execute("SELECT id FROM parse_runs WHERE status IN ('failed','cancelled','interrupted')")]
        for run_id in run_ids:
            if run_id in (ACTIVE.snapshot() if active is None else active):
                continue
            try:
                folder = folder_of(store, run_id)
            except ValueError:
                continue
            discard(folder, run_id)
    except Exception as exc:  # noqa: BLE001 - the library opens without its sweep
        log.warning("reading sweep stopped error=%s", type(exc).__name__)
