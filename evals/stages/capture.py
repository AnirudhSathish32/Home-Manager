"""Stage capture: what each stage of the reading pipeline produced for one case, saved beside the run (specs/stage-replay-evals FR-01, FR-02, FR-12; plan P3, P5).

`CaseCapture` belongs to one variant x case x repeat. `evals.run.pipeline` calls `from_library` while the case's throwaway library still exists (it copies the
reader, parser, shared page, engine, handoff and reasoning artifacts out of it, in-process and without a model); `evals.run.run` then calls `finish`, which writes the
`final` artifact and, last of all, the case's `stages.json`. Nothing here raises into the run: an artifact that cannot be made or written is `missing` in the index
(`write_failed`, `too_large`, `not_produced`), and a case whose index cannot be written leaves no folder and is counted `index_write_failed`.

Layout (plan P3), under `<run>/stages/<enc(variant)>/<case_id>/<run_index>/`:
  reader/page-<p>[-region-<r>]-<main|rescue>.txt   the raw reply of a photo page or region, exact bytes
  reader/page-<p>.json                             a text-PDF page's extraction (the saved `PDFPage`)
  parser/page-<p>[-region-<r>].json                `ParsedReply` of a photo unit; the converter's `SharedPage` of a text-PDF page
  parser/reading.json                              the run folder's `result.json` as the app saved it
  shared_page/page-<p>[-region-<r>].json           {"app": the page the later stages read, "positioned": the `spans` page with boxes | null}
  engine/page-<p>[-region-<r>].json                {"engine": <version>, "rows": {"table_engine": [...], "item_tables": [...]}}
  handoff/handoff.json                             what the reasoning model is given: lines, tables, sizes
  reasoning/attempt-<n>.request.json, .reply.txt   every extraction attempt: the request bytes, the reply text
  final/final.json                                 status, records, review status and reasons
The index holds names, enums, numbers and relative file names only, never document text.
"""

import dataclasses
from decimal import Decimal
from enum import Enum
import json
import os
from pathlib import Path
import re
import shutil

from PIL import Image

from home_manager.documents import item_tables, reading_stages, table_engine
from home_manager.documents.extraction import EXTRACTION_VERSION, line_payload
from home_manager.documents.format_parsers import FORMAT_PARSERS, POSITIONED_FORMATS, ImageFrame, parse_reply
from home_manager.documents.layout_context import HANDOFF_VERSION, context_tables, evidence_lines
from home_manager.documents.page_converters import PDF_CONVERTER_VERSION, convert_saved_image, lines_of, saved_image_page, shared_of
from home_manager.documents.pdf_reader import PDF_VERSION, PDFResult, read_result
from home_manager.documents.reading_stages import RAW_REPLY_LIMIT
from home_manager.documents.receipt_schema import VisionTables
from home_manager.documents.shadow_engine import shadow_engine_rows
from home_manager.documents.shared_page import SHARED_PAGE_VERSION
from home_manager.documents.table_engine import ENGINES_VERSION
from home_manager.models.vision import READING_FORMATS, VISION_VERSION, spotting_sent_size

from . import index as stage_index
from .paths import ArtifactWriter, Written, enc, under

READING_FILE = "parser/reading.json"
VISION_ONLY_NOT_RUN = ("reasoning", "final")  # A vision-only case stops after the handoff (FR-30).
PAGE_OF_LINE = re.compile(r"page-(\d+)-")
REPLY_PARTS = re.compile(r"raw-reply-page-(\d+)(?:-region-(\d+))?-(main|rescue)\.txt")


def plain(value):
    """`value` as plain JSON data: pydantic models, dataclasses, enums, decimals, tuples and sets turned into dicts, strings and lists."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: plain(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((plain(item) for item in value), key=str)
    if isinstance(value, Enum):
        return plain(value.value)
    if isinstance(value, (Decimal, Path)):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def handoff_line(line):
    """One handoff line as saved: what the extraction request sends for it (`extraction.line_payload`: its id, text and, when the reading knows it, its indent, taken from
    that helper so a field the request gains is saved and compared too) and its page. Its id is saved as `id`."""
    entry = dict(line_payload(line))
    entry["id"] = entry.pop("line_id")
    match = PAGE_OF_LINE.match(line.id)
    entry["page"] = int(match.group(1)) if match else 1
    return entry


def handoff_of(lines, tables, version):
    """The handoff in the plain form `handoff/handoff.json` holds, without its token count: the capture saves it and the reasoning replay recomputes it (FR-08) through
    this one function, so what is saved and what is compared cannot differ in a field the request sends. The tables are every model-read table cell the request gives."""
    return {"version": version, "lines": [handoff_line(line) for line in lines], "tables": tables, "characters": len("\n".join(line.text for line in lines))}


def stage_unit(written, unit=None):
    """A stage unit of the index from the writer's outcome."""
    return {"unit": unit, "status": written.status, "reason": written.reason, "file": written.file if written.status == "ran" else None,
            "bytes": written.bytes}


def missing(reason, unit=None):
    return {"unit": unit, "status": "missing", "reason": reason, "file": None, "bytes": None}


def not_run(reason, unit=None):
    return {"unit": unit, "status": "not_run", "reason": reason, "file": None, "bytes": None}


@dataclasses.dataclass
class Unit:
    """One thing the reader read: a page or a region, with what the stages after it need."""
    page: int
    region: int | None
    path: str  # "photo" | "pdf"
    page_object: object = None  # The saved PDFPage, for a text-PDF page.
    lines: list = dataclasses.field(default_factory=list)  # The saved lines of the page (a photo unit's whole page).
    tables: object = None  # The saved VisionTables of the page.
    region_box: object = None  # The saved Region.
    first_line: int = 0  # Index in `lines` of the unit's first line (a region's slice starts here).
    prefix: str = "line-"
    image: Path | None = None
    image_size: tuple | None = None
    rotation: int = 0
    transform: tuple | None = None  # A spotting unit's frame: the six numbers that carry the sent image to the preview (plan P3); `image_size` is then the sent size.
    attempt: str | None = None
    reply: str | None = None
    absent: str = "not_produced"  # Why there is no kept reply.

    @property
    def stem(self):
        return f"page-{self.page}" + (f"-region-{self.region}" if self.region else "")


class CaseCapture:
    """The capture of one variant x case x repeat. `outcome` after `finish`: {stage: (status, reason)}."""

    def __init__(self, run_folder, variant, case, run_index, *, identity, sampling, reading_format, mode="capture"):
        self.writer = ArtifactWriter(run_folder).scoped(f"stages/{enc(variant)}/{case.id}/{run_index}")
        self.run_folder = Path(run_folder)
        self.variant, self.case, self.run_index = variant, case, run_index
        self.identity, self.sampling, self.reading_format, self.mode = identity, sampling, reading_format, mode
        self.units = []  # Index Unit dicts.
        self.stages = {stage: [] for stage in stage_index.STAGES}
        self.versions = {"reader": PDF_VERSION, "parser": PDF_CONVERTER_VERSION, "shared_page": str(SHARED_PAGE_VERSION), "engine": ENGINES_VERSION,
                         "handoff": HANDOFF_VERSION, "extraction": EXTRACTION_VERSION}
        self.extraction = None  # (publication, result) of the case's last extraction run, read while the library exists.
        self.apps, self.positioned = {}, {}
        self.outcome = {}

    # --- From the library ---------------------------------------------------------------------------------------------------------------------------------

    def from_library(self, manager, attempts):
        """Copy the stages out of the case's library, before it is deleted. Never raises: what could not be made stays unlisted and `finish` says `not_produced`."""
        try:
            self.read_library(manager, attempts)
        except Exception:  # noqa: BLE001 - capture never changes a grade
            pass

    def read_library(self, manager, attempts):
        store = manager.store
        documents = store.documents()["items"]
        if not documents:
            return
        try:
            self.read_extraction(manager, documents[0]["id"])
        except Exception:  # noqa: BLE001
            self.extraction = None
        readings = manager.receipts.history(documents[0]["id"])
        if not readings:
            return
        run_id = readings[0]["id"]
        folder = reading_stages.folder_of(store, run_id)
        saved = (folder / "result.json").read_bytes()
        reading = read_result(json.loads(saved))
        units = self.units_of(reading, folder)
        self.find_replies(units, store, run_id, folder, attempts)
        self.write_reading(saved)
        shared = self.reader_and_parser(units, reading)
        self.shared_pages(units, reading, shared)
        self.engines(units)
        self.handoff(reading, attempts)
        self.reasoning(attempts)

    def read_extraction(self, manager, document_id):
        with manager.store.connection() as db:
            row = db.execute("SELECT id FROM extraction_runs WHERE document_id=? ORDER BY created_at DESC LIMIT 1", (document_id,)).fetchone()
        if row is not None:
            extraction = manager.extractions.get(row["id"])
            self.extraction = (extraction.get("publication"), extraction.get("result"))

    # --- Units ----------------------------------------------------------------------------------------------------------------------------------------------

    def units_of(self, reading, folder):
        """The pages and regions the reader read, in order."""
        units = []
        if isinstance(reading, PDFResult):
            for page in reading.pages:
                if page.method == "embedded_text":
                    units.append(Unit(page.number, None, "pdf", page_object=page, lines=page.lines, tables=page.vision_tables, prefix=f"page-{page.number}-line-"))
                    continue
                self.photo_units(units, page.number, page.regions, page.lines, page.vision_tables, f"page-{page.number}-line-", folder,
                                 whole=folder / f"page-{page.number}.png", rotation=0, size=None)
        else:
            self.photo_units(units, 1, reading.regions, reading.lines, reading.vision_tables, "line-", folder, whole=folder / "preview.png",
                             rotation=reading.clockwise_rotation, size=(reading.width, reading.height))
        return units

    def photo_units(self, units, number, regions, lines, tables, prefix, folder, whole, rotation, size):
        ids = {line.id: at for at, line in enumerate(lines)}
        for region in regions or [None]:
            unit = Unit(number, region.number if region else None, "photo", lines=lines, tables=tables, region_box=region, prefix=prefix, rotation=rotation)
            if region:
                unit.image = folder / (f"page-{number}-region-{region.number}.png" if prefix.startswith("page-") else f"region-{region.number}.png")
                left, top, right, bottom = region.bbox
                unit.image_size = (right - left, bottom - top)
                unit.first_line = ids.get(region.first_line, len(lines)) if region.first_line else len(lines)
            else:
                unit.image, unit.image_size = whole, size
            units.append(unit)

    def find_replies(self, units, store, run_id, folder, attempts):
        """Each photo unit's kept reply (the file the app wrote), or why it is missing."""
        found = {}
        for path in folder.iterdir():
            numbers = REPLY_PARTS.fullmatch(path.name)
            if numbers:
                found.setdefault((int(numbers.group(1)), int(numbers.group(2)) if numbers.group(2) else None), {})[numbers.group(3)] = path
        stage_record = reading_stages.record(store, run_id)
        oversize = any(len((attempt.get("text") or "").encode("utf-8")) > RAW_REPLY_LIMIT for attempt in attempts if attempt["task"] == "transcription")
        for unit in units:
            if unit.path != "photo":
                continue
            files = found.get((unit.page, unit.region), {})
            attempt = "rescue" if "rescue" in files else "main" if "main" in files else None
            if attempt is None:
                unit.absent = self.missing_reason(stage_record, unit, oversize)
                continue
            unit.attempt = attempt
            unit.reply = files[attempt].read_bytes().decode("utf-8")

    @staticmethod
    def missing_reason(stage_record, unit, oversize):
        """`too_large` or `write_failed` as the app's stage record says, else `too_large` when an attempt's text was over the limit, else `not_produced`."""
        for page in (stage_record or {}).get("pages", []):
            if page["page"] == unit.page and page.get("region") == unit.region:
                for stage in page["stages"]:
                    raw = stage.get("raw_reply")
                    if stage["name"] == "image_reader" and raw and raw.get("reason") in ("too_large", "write_failed"):
                        return raw["reason"]
        return "too_large" if oversize else "not_produced"

    def unit_entry(self, unit):
        """The index's entry for a unit, with its preprocessing and reader-frame transform when it is a photo."""
        entry = {"page": unit.page, "region": unit.region, "path": unit.path, "attempt": unit.attempt if unit.path == "photo" else None,
                 "preprocessing": None, "transform": None}
        if unit.path == "photo":
            try:
                size = unit.image_size or Image.open(unit.image).size
                unit.image_size = size
                offset = tuple(unit.region_box.bbox[:2]) if unit.region_box else (0.0, 0.0)
                if self.reading_format == "spotting":  # Boxes are 0 - 1000 of the image sent, which is not the preview's size (plan P3).
                    sent_width, sent_height = spotting_sent_size(*size)
                    frame = ImageFrame(sent_width, sent_height, (size[0] / sent_width, 0, 0, size[1] / sent_height, offset[0], offset[1]))
                    entry["preprocessing"] = {"clockwise_rotation": unit.rotation, "scale": size[0] / sent_width, "image_size": [sent_width, sent_height]}
                    unit.image_size, unit.transform = (sent_width, sent_height), frame.to_preview
                else:
                    frame = ImageFrame.of(size, 0, 1.0, offset)
                    entry["preprocessing"] = {"clockwise_rotation": unit.rotation, "scale": 1.0, "image_size": [int(size[0]), int(size[1])]}
                entry["transform"] = [float(number) for number in frame.to_preview]
            except Exception:  # noqa: BLE001 - an unreadable image leaves the entry without them
                pass
        self.units.append(entry)
        return len(self.units) - 1

    # --- Stages ---------------------------------------------------------------------------------------------------------------------------------------------

    def save(self, rel, value):
        """A JSON artifact: `value` as plain data (models, dataclasses, decimals) in the deterministic bytes of paths.artifact_json."""
        try:
            return self.writer.write_json(rel, plain(value))
        except Exception:  # noqa: BLE001
            return Written("missing", "write_failed", None, rel)

    def write_reading(self, saved):
        self.stages["parser"].append(stage_unit(self.writer.write(READING_FILE, saved)))

    def reader_and_parser(self, units, reading):
        """The reader and parser artifacts of each unit; returns the unit's saved-reading shared page (None when it cannot be converted)."""
        photo = [unit for unit in units if unit.path == "photo"]
        if photo:
            self.versions["reader"] = READING_FORMATS.get(self.reading_format, VISION_VERSION)
            self.versions["parser"] = FORMAT_PARSERS[self.reading_format].VERSION
        shared = {}
        for unit in units:
            at = self.unit_entry(unit)
            if unit.path == "pdf":
                self.stages["reader"].append(stage_unit(self.save(f"reader/{unit.stem}.json", unit.page_object), at))
                shared[at] = self.convert(unit, reading)
                self.stages["parser"].append(stage_unit(self.save(f"parser/{unit.stem}.json", shared[at]), at) if shared[at] is not None
                                             else missing("not_produced", at))
                continue
            if unit.reply is None:
                self.stages["reader"].append(missing(unit.absent, at))
                self.stages["parser"].append(missing("not_produced", at))
            else:
                self.stages["reader"].append(stage_unit(self.writer.write(f"reader/{unit.stem}-{unit.attempt}.txt", unit.reply.encode("utf-8")), at))
                try:
                    parsed = plain(parse_reply(self.reading_format, unit.attempt, unit.reply))
                    self.stages["parser"].append(stage_unit(self.save(f"parser/{unit.stem}.json", parsed), at))
                except Exception:  # noqa: BLE001
                    self.stages["parser"].append(missing("not_produced", at))
            shared[at] = self.convert(unit, reading)
        return shared

    @staticmethod
    def convert(unit, reading):
        """The page the app's converter makes of the saved reading for this unit (the region's slice for a region)."""
        try:
            if unit.region_box is not None:
                return saved_image_page(unit.page, *region_slice(unit), "vision_model", reading.parser_version)
            if unit.path == "pdf" or isinstance(reading, PDFResult):
                return shared_of(unit.page_object or reading.pages[unit.page - 1], reading.parser_version)
            return convert_saved_image(reading)[0]
        except Exception:  # noqa: BLE001
            return None

    def shared_pages(self, units, reading, shared):
        for at, unit in enumerate(units):
            app = shared.get(at)
            if app is None:
                self.stages["shared_page"].append(missing("not_produced", at))
                continue
            positioned = None
            if unit.path == "photo" and self.reading_format in POSITIONED_FORMATS and unit.reply is not None:
                try:
                    if self.reading_format == "spotting":  # The frame the index records, never sizes worked out again (plan P3).
                        frame = ImageFrame(*unit.image_size, tuple(unit.transform))
                    else:
                        offset = tuple(unit.region_box.bbox[:2]) if unit.region_box else (0.0, 0.0)
                        frame = ImageFrame.of(unit.image_size, 0, 1.0, offset)
                    positioned = FORMAT_PARSERS[self.reading_format](unit.reply, attempt=unit.attempt, line_prefix=unit.prefix, start=unit.first_line, page=unit.page, frame=frame)
                except Exception:  # noqa: BLE001
                    positioned = None
            self.apps[at], self.positioned[at] = app, positioned
            self.stages["shared_page"].append(stage_unit(self.save(f"shared_page/{unit.stem}.json", {"app": app, "positioned": positioned}), at))

    def engines(self, units):
        eligible = [at for at in sorted(self.apps) if self.apps[at].eligibility == "eligible"]
        rows = {}
        failed = False
        if eligible:
            pages = [self.apps[at] for at in eligible]
            try:
                found = {"table_engine": [row for table in table_engine.read_pages(pages, self.case.info.home_currency).tables for row in table.rows],
                         "item_tables": [row for table in item_tables.read_pages(pages).tables for row in table.rows]}
                for kind, kind_rows in found.items():
                    for row in kind_rows:
                        rows.setdefault(row.page, {"table_engine": [], "item_tables": []})[kind].append(row)
            except Exception:  # noqa: BLE001
                failed = True
        for at, unit in enumerate(units):
            if at not in self.apps:
                self.stages["engine"].append(missing("not_produced", at))
            elif at in eligible:
                if failed:
                    self.stages["engine"].append(not_run("engine_unsupported", at))
                else:
                    page_rows = rows.get(unit.page, {"table_engine": [], "item_tables": []})
                    self.stages["engine"].append(stage_unit(self.save(f"engine/{unit.stem}.json", {"engine": ENGINES_VERSION, "rows": page_rows}), at))
            elif self.positioned.get(at) is not None and self.positioned[at].eligibility == "eligible":
                try:
                    shadow = shadow_engine_rows(self.positioned[at])
                    self.stages["engine"].append(stage_unit(self.save(f"engine/{unit.stem}.json", {"engine": ENGINES_VERSION, "rows": shadow}), at))
                except Exception:  # noqa: BLE001
                    self.stages["engine"].append(not_run("engine_unsupported", at))
            else:
                page = self.positioned[at] if self.positioned.get(at) is not None else self.apps[at]
                self.stages["engine"].append(not_run(page.eligibility, at))

    def handoff(self, reading, attempts):
        try:
            lines = evidence_lines(reading)
            tables = context_tables(reading)
            first = next((attempt for attempt in attempts if attempt["task"] == "extraction"), None)
            tokens = ((first or {}).get("metrics") or {}).get("prompt_tokens")
            value = {**handoff_of(lines, tables, HANDOFF_VERSION), "prompt_tokens": tokens if isinstance(tokens, int) else None}
            self.stages["handoff"].append(stage_unit(self.save("handoff/handoff.json", value)))
        except Exception:  # noqa: BLE001
            self.stages["handoff"].append(missing("not_produced"))

    def reasoning(self, attempts):
        for number, attempt in enumerate((attempt for attempt in attempts if attempt["task"] == "extraction"), 1):
            body = attempt.get("request_body")
            if isinstance(body, bytes):
                self.stages["reasoning"].append(stage_unit(self.writer.write(f"reasoning/attempt-{number}.request.json", body)))
            else:
                self.stages["reasoning"].append(missing("not_produced"))
            if isinstance(attempt.get("text"), str):  # A failed request has no reply.
                self.stages["reasoning"].append(stage_unit(self.writer.write(f"reasoning/attempt-{number}.reply.txt", attempt["text"].encode("utf-8"))))

    # --- The end ----------------------------------------------------------------------------------------------------------------------------------------------

    def unscored(self, state, reason):
        """A case that was never read (a donated-reading case with no donated reply, or one the app's reader refuses; specs/donate-raw-replies FR-14): every stage is the one
        unit `state` (`not_run` or `missing`) with `reason`, and the case folder holds the index alone. `pipeline`'s `finally` runs `from_library` even after the seed raised,
        so whatever it wrote for this variant, case and repeat is removed first, by the writer's own prefix and only inside the run folder (`remove_folder`)."""
        self.remove_folder()
        self.units, self.extraction, self.apps, self.positioned = [], None, {}, {}
        unit = {"not_run": not_run, "missing": missing}[state](reason)
        self.stages = {stage: [dict(unit)] for stage in stage_index.STAGES}

    def finish(self, status, record):
        """Write `final` and then the index. Returns {stage: (status, reason)} (all `missing: index_write_failed` when the index could not be written)."""
        try:
            if status != "error":  # A case that raised returned no record: `final` was not produced, whatever the library holds.
                self.write_final(status, record)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.write_index()
        except Exception:  # noqa: BLE001
            self.remove_folder()
            self.outcome = {stage: ("missing", "index_write_failed") for stage in stage_index.STAGES}
        return self.outcome

    def write_final(self, status, record):
        if self.extraction is None:
            return
        publication, result = self.extraction
        if isinstance(publication, dict) and publication.get("segments"):
            review = [segment.get("review_status") for segment in publication["segments"]]
        else:
            review = (publication or {}).get("review_status") if isinstance(publication, dict) else None
        records = record if isinstance(record, list) else [] if record is None else [record]
        reasons = [str(reason) for reason in ((result or {}).get("issues") or [])] if isinstance(result, dict) else []
        self.stages["final"].append(stage_unit(self.save("final/final.json", {"status": status, "records": records, "review_status": review,
                                                                                            "review_reasons": reasons})))

    def write_index(self):
        stages = {}
        for stage in stage_index.STAGES:
            listed = self.stages[stage] or [not_run("vision_only") if self.mode == "vision_only" and stage in VISION_ONLY_NOT_RUN else missing("not_produced")]
            status, reason = stage_index.combine([stage_index.StageUnit.model_validate(unit) for unit in listed])
            stages[stage] = {"status": status, "reason": reason, "units": listed}
        info = self.case.info
        index = stage_index.StageIndex.model_validate({
            "schema": stage_index.SCHEMA, "variant": self.variant, "case_id": self.case.id, "run_index": self.run_index, "split": info.split,
            "used_for_tuning": info.used_for_tuning, "source_kind": info.source_kind, "document_type": info.document_type, "identity": self.identity,
            "sampling": self.sampling, "mode": self.mode, "versions": self.versions, "units": self.units, "stages": stages})
        written = self.writer.write("stages.json", stage_index.dumps(index))
        if written.status != "ran":
            raise OSError("The index was not written.")
        self.outcome = {stage: (entry["status"], entry["reason"]) for stage, entry in stages.items()}

    def remove_folder(self):
        """A case whose index is not written leaves no folder, unless the folder lies outside the run folder (a symlink): then nothing is touched."""
        folder = self.run_folder / self.writer.prefix
        try:
            if under(os.path.realpath(folder), os.path.realpath(self.run_folder)) and not os.path.islink(folder):
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


def region_slice(unit):
    """The saved lines of one region and the saved tables whose cells cite only those lines: the arguments of the saved-image converter for it."""
    region = unit.region_box
    lines = unit.lines[unit.first_line:]
    last = next((at for at, line in enumerate(lines) if line.id == region.last_line), None)
    lines = lines[:last + 1] if last is not None else []
    ids = {line.id for line in lines}
    tables = unit.tables
    kept = [table for table in (tables.tables if tables else [])
            if all(row.line_id in ids and all(cell.line_id in ids for cell in row.cells) for row in [*table.header_rows, *table.rows])]
    return lines_of(lines), VisionTables(origin=tables.origin if tables else "reported", tables=kept)
