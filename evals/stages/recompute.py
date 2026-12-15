"""Recompute the code stages of one captured case from the artifacts along its replay chain, with the current checkout's code and no model (specs/stage-replay-evals
FR-06, FR-07, FR-09, FR-10, FR-11; plan P9.3).

`Replayed` is a `CaseCapture` that takes its inputs from the chain instead of from a throwaway library: it reuses capture's own functions for the shared pages, the engines
and the handoff, so an unpatched replay produces the bytes capture wrote (the identity checkpoint, docs/evals.md "Stage capture and replay"). What it adds:

  parser       each kept reply is parsed again, and the saved reading is rebuilt from the replies by a line-for-line mirror of the app function that made it
               (`vision.transcribe_preview` for an image reading, `pdf_reader.complete_pdf`'s vision branch for the scanned pages of a PDF reading)
  pdf          the case original is read again in-process (`pdf_reader.worker`), then the app's own `complete_pdf` makes the reading, with the vision call swapped for
               the chain's kept replies for the duration of that call only (`replayed_vision`): no model is contacted
  shared_page  the converters run on the (current or rebuilt) reading; `engine` runs on the shared pages found in the chain; `handoff` on the reading

Nothing here calls a vision or a reasoning model, and nothing here modifies a run it reads from.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import tempfile

from pydantic import ValidationError

from home_manager.documents import format_parsers, pdf_reader
from home_manager.documents.format_parsers import FORMAT_PARSERS, POSITIONED_FORMATS
from home_manager.documents.layout_context import HANDOFF_VERSION
from home_manager.documents.page_converters import PDF_CONVERTER_VERSION
from home_manager.documents.pdf_reader import PDF_VERSION, PDFPage, PDFResult, read_result
from home_manager.documents.receipt_schema import Issue, ReceiptResult, TextLine, VisionTables, code_transcript
from home_manager.documents.shared_page import SHARED_PAGE_VERSION, SharedPage
from home_manager.documents.table_engine import ENGINES_VERSION
from home_manager.documents.vision_tables import validate_tables
from home_manager.library.storage import digest_file
from home_manager.models import vision

from . import index as stage_index
from .capture import READING_FILE, CaseCapture, Unit, missing, not_run, stage_unit
from .paths import remove_inside, under

# The stages a replay of each stage recomputes, in chain order, and the steps that make them.
RECOMPUTED = {"parser": ("parser", "shared_page", "engine", "handoff"), "pdf": ("reader", "parser", "shared_page", "engine", "handoff"),
              "shared_page": ("shared_page", "engine", "handoff"), "engine": ("engine", "handoff"), "handoff": ("handoff",)}
STEPS = {"parser": ("parse", "shared_page", "engine", "handoff"), "pdf": ("read", "shared_page", "engine", "handoff"), "shared_page": ("shared_page", "engine", "handoff"),
         "engine": ("engine", "handoff"), "handoff": ("handoff",)}
STEP_STAGES = {"parse": ("parser",), "read": ("reader", "parser"), "shared_page": ("shared_page",), "engine": ("engine",), "handoff": ("handoff",)}
CODE_STAGES = tuple(RECOMPUTED)
VISION_CODES = ("vision_table_invalid", "vision_positions_unusable")
IMAGE_CODES = ("unreadable_text", *VISION_CODES)
PAGE_OF_ISSUE = re.compile(r"Page (\d+)")
PAGE_FILE = re.compile(r"page-(\d+)(?:-region-(\d+))?\.png")


class Unscored(Exception):
    """A case that is reported and not scored: `reason` is the index reason it carries."""
    reason = "not_produced"


class NotInChain(Unscored):
    reason = "not_in_chain"


class Incompatible(Unscored):
    reason = "incompatible"


class OriginalAbsent(Unscored):
    reason = "original_absent"


class NoIndex(Unscored):
    reason = "index_write_failed"


# --- The saved reading, rebuilt from the replies (P9.3) --------------------------------------------------------------------------------------------------------

def reading_of(reply, fmt):
    """The `VisionText` the app makes of one kept reply: `reply` is (attempt, text)."""
    attempt, text = reply
    return vision._reading(format_parsers.parse_reply(fmt, attempt, text), text, attempt)


def rebuild_image(saved, replies, fmt):
    """As `vision.transcribe_preview` (the lines numbered across regions, the tables validated against them, the model text, each region's line range and the issues
    the replies decide); every other field is the saved reading's own. Returns the bytes the app would have written to `result.json`."""
    regions = [region.model_copy() for region in saved.regions]
    parts = list(regions) or [None]
    readings = []
    for region in parts:
        key = (1, region.number if region else None)
        if key not in replies:
            raise NotInChain
        readings.append(reading_of(replies[key], fmt))
    full_text, lines, tables = "\n".join(reading.full_text for reading in readings), [], []
    for region, reading in zip(parts, readings):
        start = len(lines)
        lines += [TextLine(id=f"line-{start + number}", text=line, block_ids=[], indent=indent) for number, (line, indent) in enumerate(reading.lines, 1)]
        if reading.tables:
            tables.extend(validate_tables(reading.tables, lines, index_offset=start, table_start=len(tables) + 1).tables)
        if region:
            region.first_line, region.last_line = lines[start].id, lines[-1].id
    issues = [issue for issue in saved.issues if issue.code not in IMAGE_CODES]
    if any(marker in full_text.lower() for marker in ("[unreadable]", "[no visible text]")):
        issues.append(Issue(code="unreadable_text", message="The model marked some content unreadable. Inspect the source image."))
    if any(reading.table_issue for reading in readings):
        issues.append(Issue(code="vision_table_invalid", message="The model's table structure could not be validated against the transcription; review table values "
                                                                  "against the source image."))
    if notes := [note for reading in readings for note in reading.notes]:
        issues.append(Issue(code="vision_positions_unusable", message=" ".join(dict.fromkeys(notes))))
    data = saved.model_dump()
    data.update(model_text=full_text, lines=lines, vision_tables=VisionTables(tables=tables), extracted_text=full_text + code_transcript(saved.codes),
                regions=[region.model_dump() for region in regions], issues=issues)
    return ReceiptResult.model_validate(data).model_dump_json()


def rebuild_pdf(saved, replies, fmt):
    """As `pdf_reader.complete_pdf`'s vision branch for each scanned page (`page-N-line-<n>` ids, the tables validated with the page's prefix, each region's line range,
    the page-numbered issues); an `embedded_text` page and every issue that is not a vision issue are the saved reading's own, in the saved order of the pages."""
    pages, fresh = [], {}
    for page in saved.pages:
        if page.method == "embedded_text":
            pages.append(page)
            continue
        number, regions = page.number, [region.model_copy() for region in page.regions]
        readings, found = [], []
        for region in regions or [None]:
            key = (number, region.number if region else None)
            if key not in replies:
                raise NotInChain
            readings.append(reading_of(replies[key], fmt))
            if readings[-1].table_issue:
                found.append(Issue(code="vision_table_invalid", message=f"Page {number} table structure could not be validated; review table values against the source page."))
            if readings[-1].notes:
                found.append(Issue(code="vision_positions_unusable", message=f"Page {number}: {' '.join(readings[-1].notes)}"))
        lines, tables = [], []
        for region, reading in zip(regions or [None], readings):
            start = len(lines)
            lines += [TextLine(id=f"page-{number}-line-{start + index}", text=line, block_ids=[], indent=indent) for index, (line, indent) in enumerate(reading.lines, 1)]
            if reading.tables:
                tables.extend(validate_tables(reading.tables, lines, prefix=f"page-{number}-", index_offset=start, table_start=len(tables) + 1).tables)
            if region and len(lines) > start:
                region.first_line, region.last_line = lines[start].id, lines[-1].id
        pages.append(PDFPage(number=number, method=page.method, lines=lines, regions=regions, vision_tables=VisionTables(tables=tables), layout=page.layout))
        fresh[number] = found
    kept, other = {}, []
    for issue in saved.issues:
        if issue.code in VISION_CODES:
            continue
        number = PAGE_OF_ISSUE.match(issue.message)
        (kept.setdefault(int(number.group(1)), []) if number else other).append(issue)
    issues = []
    for page in saved.pages:
        issues += kept.get(page.number, []) + fresh.get(page.number, [])
    result = PDFResult(parser_version=saved.parser_version, input_hash=saved.input_hash, page_hashes=saved.page_hashes, pages=pages, issues=issues + other)
    return result.model_dump_json()


def rebuild_reading(saved, replies, fmt):
    """The bytes of the saved reading `saved` (the chain's `parser/reading.json`) made again from `replies` ({(page, region): (attempt, text)}) by current code."""
    if json.loads(saved).get("transcription_method") == "pdf_pages":
        return rebuild_pdf(PDFResult.model_validate_json(saved), replies, fmt)
    return rebuild_image(ReceiptResult.model_validate_json(saved), replies, fmt)


@contextmanager
def replayed_vision(replies, fmt):
    """`home_manager.models.vision.transcribe` (looked up by `complete_pdf` at call time) swapped, for the duration of the block only, for a stand-in that never contacts
    a server: for page N (and region R) it returns the reading the app makes of the chain's kept reply for that unit, and raises `NotInChain` when the chain holds none."""
    real = vision.transcribe

    def stand_in(config, image_path, work=None):
        found = PAGE_FILE.fullmatch(Path(image_path).name)
        key = (int(found.group(1)), int(found.group(2)) if found.group(2) else None) if found else None
        if key not in replies:
            raise NotInChain
        return reading_of(replies[key], fmt)

    vision.transcribe = stand_in
    try:
        yield
    finally:
        vision.transcribe = real


def read_pdf(original, replies, fmt):
    """The bytes `complete_pdf` writes to `result.json` for a PDF read again from `original`: text pages from the current extractor (run in-process, so a test's patch of
    `pdf_reader.worker` reaches it), scanned pages from the kept replies. `digest` is the hash the app stamps on the layouts and passes as the run's blob hash."""
    digest = digest_file(Path(original))
    with tempfile.TemporaryDirectory(prefix="hm-replay-") as temporary:
        folder = Path(temporary)
        pdf_reader.worker(str(original), folder)
        with replayed_vision(replies, fmt):
            pdf_reader.complete_pdf(folder, None, digest)
        return (folder / "result.json").read_bytes()


# --- One case ---------------------------------------------------------------------------------------------------------------------------------------------------

class Replayed(CaseCapture):
    """The replay of one variant x case x repeat of a baseline run.

    `chain` is the baseline's `Chain`; `base` is the nearest index of the case along it (units, identity, sampling and the versions are the baseline's own). `execute`
    recomputes the stages of `stage`, never raising: `outcome` is ("replayed", None), ("not_scored", <reason>) or ("error", <exception class>)."""

    def __init__(self, run_folder, variant, case, run_index, *, chain, base, stage, fmt, identity=None, sampling=None):
        """`base` is None for a case whose capture left no index (`index_write_failed`); `identity` and `sampling` (the baseline run's own) then stand in for the index's."""
        super().__init__(run_folder, variant, case, run_index, identity=base.identity.model_dump(mode="json") if base else identity,
                         sampling=base.sampling.model_dump(mode="json") if base else sampling, reading_format=fmt, mode="replay")
        self.chain, self.base, self.stage, self.fmt = chain, base, stage, fmt
        self.recomputed = RECOMPUTED[stage]
        self.units = [unit.model_dump(mode="json") for unit in base.units] if base else []
        self.failed_stage = None  # The first recomputed stage that could not be made (the reason's own stage).
        if base:
            self.versions = base.versions.model_dump()
        self.reading = None
        self.objects = None
        self.status = ("replayed", None)
        self.applicable = True

    # --- Inputs from the chain ------------------------------------------------------------------------------------------------------------------------------

    def found(self, stage, key):
        return self.chain.read(self.variant, self.case.id, self.run_index, stage, key)

    def current_reading(self):
        """The reading the later stages read: the one this replay rebuilt, else the chain's `parser/reading.json`."""
        if self.reading is None:
            data = self.found("parser", None)
            if data is None:
                raise NotInChain
            try:
                self.reading = read_result(json.loads(data))
            except (ValueError, ValidationError):
                raise Incompatible from None
        return self.reading

    def replies(self, wanted):
        """{(page, region): (attempt, text)} of the photo units' kept replies; the units in `wanted` (a set of keys, or None for every photo unit) must all be there."""
        found = {}
        for unit in self.base.units:
            key = (unit.page, unit.region)
            if unit.path != "photo" or (wanted is not None and key not in wanted):
                continue
            data = self.found("reader", key)
            if data is None:
                raise NotInChain
            found[key] = (unit.attempt or "main", data.decode("utf-8"))
        return found

    def unit_objects(self, reading):
        """The capture `Unit` of each index unit, made from `reading` (the saved reading's pages, lines, tables and regions)."""
        objects = []
        for entry in self.base.units:
            try:
                number = entry.page
                if entry.path == "pdf":
                    page = reading.pages[number - 1]
                    objects.append(Unit(number, None, "pdf", page_object=page, lines=page.lines, tables=page.vision_tables, prefix=f"page-{number}-line-"))
                    continue
                if isinstance(reading, PDFResult):
                    page = reading.pages[number - 1]
                    lines, tables, regions, prefix = page.lines, page.vision_tables, page.regions, f"page-{number}-line-"
                else:
                    lines, tables, regions, prefix = reading.lines, reading.vision_tables, reading.regions, "line-"
                box = next((region for region in regions if region.number == entry.region), None) if entry.region else None
                if entry.region and box is None:
                    raise ValueError("A region the index names is not in the reading.")
                unit = Unit(number, entry.region, "photo", lines=lines, tables=tables, region_box=box, prefix=prefix,
                            rotation=entry.preprocessing.clockwise_rotation if entry.preprocessing else 0, attempt=entry.attempt)
                if box:
                    ids = {line.id: at for at, line in enumerate(lines)}
                    unit.first_line = ids.get(box.first_line, len(lines)) if box.first_line else len(lines)
                unit.image_size = tuple(entry.preprocessing.image_size) if entry.preprocessing else None
                unit.transform = tuple(entry.transform) if entry.transform else None
                objects.append(unit)
            except (IndexError, ValueError):
                raise Incompatible from None
        return objects

    # --- Steps ------------------------------------------------------------------------------------------------------------------------------------------------

    def step_parse(self):
        """parser: each photo unit's kept reply parsed again, and the saved reading rebuilt from them."""
        replies = self.replies(None)
        template = self.found("parser", None)
        if template is None:
            raise NotInChain
        try:
            data = rebuild_reading(template, replies, self.fmt)
        except ValidationError:
            raise Incompatible from None
        self.reading = read_result(json.loads(data))
        self.stages["parser"].append(stage_unit(self.writer.write(READING_FILE, data.encode("utf-8"))))
        for at, entry in enumerate(self.base.units):
            if entry.path != "photo":
                self.stages["parser"].append(not_run("not_applicable", at))
                continue
            stem = f"page-{entry.page}" + (f"-region-{entry.region}" if entry.region else "")
            self.stages["parser"].append(stage_unit(self.save(f"parser/{stem}.json", format_parsers.parse_reply(self.fmt, entry.attempt or "main", replies[(entry.page, entry.region)][1])), at))
        self.versions["parser"] = FORMAT_PARSERS[self.fmt].VERSION if any(entry.path == "photo" for entry in self.base.units) else PDF_CONVERTER_VERSION

    def step_read(self):
        """reader and parser of a PDF: the original read again, the scanned pages from the kept replies."""
        try:
            original = self.case.original
        except ValueError:
            raise OriginalAbsent from None
        if os.path.islink(original) or not under(os.path.realpath(original), os.path.realpath(self.case.folder)):
            raise OriginalAbsent  # An original that is a link out of the case's own folder is never read (FR-09).
        scanned = {(entry.page, entry.region) for entry in self.base.units if entry.path == "photo"}
        data = read_pdf(original, self.replies(scanned), self.fmt)
        reading = read_result(json.loads(data))
        pages = {entry.page: entry.path for entry in self.base.units}
        if not isinstance(reading, PDFResult) or len(reading.pages) != len(pages) or any(
                (page.method == "embedded_text") != (pages.get(page.number) == "pdf") for page in reading.pages):
            raise Incompatible  # The extractor now reads a different page structure than the baseline holds replies for.
        self.reading = reading
        self.stages["parser"].append(stage_unit(self.writer.write(READING_FILE, data)))
        for at, unit in enumerate(self.unit_objects(reading)):
            if unit.path != "pdf":
                self.stages["reader"].append(not_run("not_applicable", at))
                self.stages["parser"].append(not_run("not_applicable", at))
                continue
            self.stages["reader"].append(stage_unit(self.save(f"reader/{unit.stem}.json", unit.page_object), at))
            converted = self.convert(unit, reading)
            self.stages["parser"].append(stage_unit(self.save(f"parser/{unit.stem}.json", converted), at) if converted is not None else missing("not_produced", at))
        self.versions["reader"], self.versions["parser"] = PDF_VERSION, PDF_CONVERTER_VERSION

    def step_shared_page(self):
        reading = self.current_reading()
        self.objects = units = self.unit_objects(reading)
        if self.fmt in POSITIONED_FORMATS:  # The positioned page is the reply parsed with the index's frame.
            replies = self.replies({(unit.page, unit.region) for unit in units if unit.path == "photo"})
            for unit in units:
                if unit.path == "photo":
                    unit.attempt, unit.reply = replies[(unit.page, unit.region)]
        self.shared_pages(units, reading, {at: self.convert(unit, reading) for at, unit in enumerate(units)})
        self.versions["shared_page"] = str(SHARED_PAGE_VERSION)

    def step_engine(self):
        reading = self.current_reading()
        if self.objects is None:
            self.objects = self.unit_objects(reading)
        if not self.apps:  # The shared pages the engines read are the chain's (the replay of an earlier stage, or the capture).
            for at, unit in enumerate(self.objects):
                data = self.found("shared_page", (unit.page, unit.region))
                if data is None:
                    raise NotInChain
                try:
                    kept = json.loads(data)
                    self.apps[at] = SharedPage.model_validate(kept["app"])
                    self.positioned[at] = SharedPage.model_validate(kept["positioned"]) if kept.get("positioned") else None
                except (ValueError, KeyError, TypeError, ValidationError):
                    raise Incompatible from None
        self.engines(self.objects)
        self.versions["engine"] = ENGINES_VERSION

    def step_handoff(self):
        reading = self.current_reading()
        tokens = None
        data = self.found("handoff", None)
        if data is not None:
            try:
                tokens = json.loads(data).get("prompt_tokens")
            except (ValueError, AttributeError):
                tokens = None
        self.handoff(reading, [{"task": "extraction", "metrics": {"prompt_tokens": tokens}}] if isinstance(tokens, int) else [])
        self.versions["handoff"] = HANDOFF_VERSION

    # --- Running ------------------------------------------------------------------------------------------------------------------------------------------------

    def applicable_stage(self):
        """Whether the replayed stage exists for this case at all (FR-10): `parser` needs a photo unit, `pdf` a PDF original."""
        if self.stage == "parser":
            return any(entry.path == "photo" for entry in self.base.units)
        if self.stage == "pdf":
            return self.case.info.source_kind in ("native_pdf", "image_pdf") or any(entry.path == "pdf" for entry in self.base.units)
        return True

    def execute(self):
        """Recompute; returns the outcome. Never raises (a KeyboardInterrupt is not an `Exception`)."""
        step = None
        try:
            if self.base is None:
                raise NoIndex
            if not self.applicable_stage():
                self.applicable = False
                self.mark(self.recomputed, [not_run("not_applicable", at) for at, _ in enumerate(self.base.units)] or [not_run("not_applicable")])
                self.status = ("not_scored", "not_applicable")
            else:
                for step in STEPS[self.stage]:
                    getattr(self, f"step_{step}")()
                    step = None
                self.status = self.derived_status()
        except Unscored as exc:
            self.fail(step, exc.reason)
            self.status = ("not_scored", exc.reason)
        except Exception as exc:  # noqa: BLE001 - one broken case never stops a replay; the class alone is reported
            self.fail(step, "not_produced")
            self.status = ("error", type(exc).__name__)
        return self.status

    def derived_status(self):
        """A case whose recomputed stage ended `missing` is not scored, with that reason; otherwise it is replayed."""
        for stage in self.recomputed:
            for unit in self.stages[stage]:
                if unit["status"] == "missing":
                    return "not_scored", unit["reason"]
        return "replayed", None

    def mark(self, stages, units):
        for stage in stages:
            self.stages[stage] = [dict(unit) for unit in units]

    def fail(self, step, reason):
        """A step that did not finish: its files are removed and its stages, and those of every later step, are `missing` with `reason`; earlier steps keep theirs."""
        order = list(STEPS[self.stage])
        later = order[order.index(step):] if step in order else order
        self.failed_stage = STEP_STAGES[later[0]][0]
        folder = self.run_folder / self.writer.prefix
        for name in later:
            for stage in STEP_STAGES[name]:
                remove_inside(folder / stage, self.run_folder)  # Never follows a link out of the replay run.
                self.stages[stage] = [missing(reason)]

    # --- The index ------------------------------------------------------------------------------------------------------------------------------------------------

    def carried(self, stage):
        """A stage this replay did not recompute: the baseline's units, a unit that ran listed with no file and the run along the chain that holds it."""
        if self.base is None:
            return [missing("index_write_failed")]
        entry = self.base.stages[stage]
        if not entry.units:
            return None
        listed = []
        for unit in entry.units:
            key = None if unit.unit is None else (self.base.units[unit.unit].page, self.base.units[unit.unit].region)
            if unit.status != "ran":
                listed.append({"unit": unit.unit, "status": unit.status, "reason": unit.reason, "file": None, "bytes": None})
                continue
            holder = self.chain.find(self.variant, self.case.id, self.run_index, stage, key)
            listed.append({"unit": unit.unit, "status": "ran", "reason": None, "file": None, "bytes": None, "from": holder[0].name} if holder
                          else missing("not_in_chain", unit.unit))
        return listed

    def write_index(self):
        stages = {}
        for stage in stage_index.STAGES:
            listed = self.stages[stage] or [missing("not_produced")] if stage in self.recomputed else self.carried(stage)
            if listed is None:
                entry = self.base.stages[stage]
                stages[stage] = {"status": entry.status, "reason": entry.reason, "units": []}
                continue
            status, reason = stage_index.combine([stage_index.StageUnit.model_validate(unit) for unit in listed])
            stages[stage] = {"status": status, "reason": reason, "units": listed}
        info = self.case.info
        index = stage_index.StageIndex.model_validate({
            "schema": stage_index.SCHEMA, "variant": self.variant, "case_id": self.case.id, "run_index": self.run_index, "split": info.split,
            "used_for_tuning": info.used_for_tuning, "source_kind": info.source_kind, "document_type": info.document_type, "identity": self.identity,
            "sampling": self.sampling, "mode": "replay", "versions": self.versions, "units": self.units, "stages": stages})
        written = self.writer.write("stages.json", stage_index.dumps(index))
        if written.status != "ran":
            raise OSError("The index was not written.")
        self.outcome = {stage: (entry["status"], entry["reason"]) for stage, entry in stages.items()}

    def finish(self):
        """Write the index, last of all. Returns {stage: (status, reason)}: all `missing: index_write_failed` when it could not be written (the case's folder is removed)."""
        try:
            self.write_index()
        except Exception:  # noqa: BLE001
            self.remove_folder()
            self.outcome = {stage: ("missing", "index_write_failed") for stage in stage_index.STAGES}
        return self.outcome
