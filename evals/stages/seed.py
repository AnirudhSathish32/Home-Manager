"""Seeding a throwaway library with a reading, so the app's own extraction runs on it with no vision model (specs/stage-replay-evals FR-06, FR-07, FR-20;
plan P9.4 and P9a).

`SavedReading` seeds the reading a capture saved (`parser/reading.json`, the bytes of the run folder's `result.json`); `KnownGood` builds the reading from the case's
truth file with the app's own reader code (`vision.transcribe_preview` for a picture, `pdf_reader.complete_pdf` for a PDF) and a stand-in for the one model call that
answers from the truth. Both go through the app's own `ReceiptService`: `enqueue` (the parse row, never run), the no-model reader child that prepares the previews
`publish` checks, the reading as the run folder's `result.json`, `publish`. The caller then starts the app's extraction on the published reading.

No vision model is configured in a seeded library and no function here contacts a server. Docs: docs/evals.md "Stage capture and replay".
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re

from pydantic import ValidationError

from home_manager.core.jobs import Work
from home_manager.documents import layout_context, pdf_reader, reading_stages
from home_manager.documents.extraction import EXTRACTION_VERSION
from home_manager.documents.pdf_reader import PDF_VERSION, read_result
from home_manager.documents.receipt_service import ReceiptService
from home_manager.models import vision
from home_manager.models.vision import READING_FORMATS, VisionConfig

from . import index as stage_index
from . import recompute
from . import truth as stage_truth
from .capture import CaseCapture, handoff_of, missing, plain
from .paths import artifact_json, under

IMAGE_FILE = re.compile(r"(?:page-(\d+)|preview)\.png")
KNOWN_GOOD = "known-good"  # The label the known-good variant gives its reading's "model" (there is none).
DONATED = "donated-reading"  # The label a donated-reading run gives its reading's "model" (there is none).
DONATED_FORMAT = "v7-lines"  # The one reading format donated replies are read with; a reply made with another prompt is refused.
DONATED_IMAGE = re.compile(r"(?:preview|region-(\d+)|page-(\d+)(?:-region-(\d+))?)\.png")  # The names the app's reader gives the images it asks the model about.


class NoDonatedReading(ValueError):
    """The case has no donated replies and the app asked for a vision reading of one of its pages: nothing to seed from, so the case is `not_run`, not a guess."""


class SeedRefused(ValueError):
    """The app's own checks refused the seeded reading (a version, a hash or a preview it no longer accepts): the case is `incompatible`, not a guess."""


def child_environment(folder):
    """The reader child's environment, as `ReceiptService.run` makes it."""
    env = {key: value for key, value in os.environ.items() if key.upper() in ("SYSTEMROOT", "WINDIR", "PATH", "COMSPEC")}
    env.update({"TEMP": str(folder), "TMP": str(folder), "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2"})
    return env


def prepare(manager, document, vision_config, rotation, timeout=180):
    """The queued (never run) parse row of `document` and its folder holding what the app's no-model reader child prepares (previews, regions, `pages.json`).
    Returns (run_id, folder, run)."""
    service = manager.receipts
    run_id, _ = service.enqueue(document["id"], rotation=rotation, vision=vision_config, identity=None)
    run = service.get(run_id)
    folder = service.folder(run_id)
    folder.mkdir(exist_ok=True)
    source = manager.store.blob_path(run["blob_hash"])
    pdf = run["parser_version"] == PDF_VERSION
    ReceiptService.child("home_manager.documents.pdf_reader" if pdf else "home_manager.documents.receipt_worker", source, folder, str(rotation),
                         child_environment(folder), Work.detached(), timeout)
    return run_id, folder, run


def publish(manager, run_id):
    """`ReceiptService.publish`, its refusals as `SeedRefused`."""
    try:
        manager.receipts.publish(run_id)
    except (ValueError, OSError, ValidationError):
        raise SeedRefused("The app no longer accepts this saved reading.") from None


def rotation_of(data):
    """The clockwise rotation a saved reading was made with (0 for a PDF)."""
    value = json.loads(data).get("clockwise_rotation", 0)
    return value if value in (0, 90, 180, 270) else 0


class SavedReading:
    """The reading a capture saved, published as it was (plan P9.4). `label` stands for the vision model the capture used."""

    def __init__(self, data, label):
        self.data, self.label = data, label

    def publish(self, manager, document, base_url):
        try:
            rotation = rotation_of(self.data)
            config = VisionConfig(base_url=base_url, model=self.label)
            run_id, folder, _ = prepare(manager, document, config, rotation)
        except (ValueError, ValidationError):
            raise SeedRefused("The app no longer accepts this saved reading.") from None
        (folder / "result.json").write_bytes(self.data)
        publish(manager, run_id)
        return run_id


@contextmanager
def truth_vision(replies):
    """`vision.transcribe` (looked up at call time by `transcribe_preview` and `complete_pdf`) swapped, for the block only, for a stand-in that never contacts a server:
    it answers a page's image with the reading the app makes of that page's truth reply (`replies`: {page: (format, reply text)})."""
    real = vision.transcribe

    def stand_in(config, image_path, work=None):
        found = IMAGE_FILE.fullmatch(Path(image_path).name)
        page = int(found.group(1) or 1) if found else None
        if page not in replies:
            raise ValueError("Known-good inputs do not read a page held in pieces.")
        fmt, text = replies[page]
        return vision._reading(vision.parse_reply(fmt, "main", text), text, "main")

    vision.transcribe = stand_in
    try:
        yield
    finally:
        vision.transcribe = real


class KnownGood:
    """A known-good reading built from the case's truth file (plan P9a): a text-PDF page whose text layer is the printed lines is read as the app reads it, one that
    is not (today `f2ecd79187d36774`, docs/evals.md "Stage capture and replay") is read from the truth lines; a picture is read from a `v7-lines` reply of the printed
    lines. `format` is the reading format of the case (`spans` when the picture's boxes are known). After `publish`: `pages` (text-PDF pages read), `from_truth`."""

    def __init__(self, case):
        self.case = case
        self.truth = stage_truth.read_truth(case)
        self.pages = self.from_truth = 0
        self.format = stage_truth.known_format(self.truth) if case.original.suffix != ".pdf" else "v7-lines"

    def publish(self, manager, document, base_url):
        config = VisionConfig(base_url=base_url, model=KNOWN_GOOD)
        run_id, folder, run = prepare(manager, document, config, 0)
        keeper = reading_stages.ReplyKeeper(folder, run_id, config.model)
        replies = stage_truth.truth_replies(self.truth, self.format)
        with truth_vision(replies):
            if run["parser_version"] == PDF_VERSION:
                self.pages, self.from_truth = stage_truth.substitute_text(folder, self.truth)
                pdf_reader.complete_pdf(folder, config, run["blob_hash"], Work.detached(), keeper)
            else:
                vision.transcribe_preview(folder, config, Work.detached(), keeper)
        reading_stages.write_record(folder, run_id, run["parser_version"], keeper)
        publish(manager, run_id)
        return run_id


@contextmanager
def donated_vision(replies):
    """`vision.transcribe` swapped, for the block only, for a stand-in that never contacts a server: it answers the image the app asks about with the reading the app makes of
    the donated reply of that unit, and yields the set of units it was asked for. `replies` is the case's {(page, region): (attempt, text)}, or None for a case with none.
    The image names map to the unit: `preview.png` is (1, None), `region-R.png` (1, R), `page-N.png` (N, None), `page-N-region-R.png` (N, R). It raises `NoDonatedReading`
    when the case has no replies at all, and `SeedRefused` for a unit with no reply or a reply the app cannot read (the app's reader does not catch it)."""
    real = vision.transcribe
    asked = set()

    def stand_in(config, image_path, work=None):
        found = DONATED_IMAGE.fullmatch(Path(image_path).name)
        if found is None:
            raise SeedRefused("The app asked for an image no donated reply stands for.")
        if not replies:
            raise NoDonatedReading("The case has no donated reading.")
        if found.group(2):
            unit = (int(found.group(2)), int(found.group(3)) if found.group(3) else None)
        else:
            unit = (1, int(found.group(1)) if found.group(1) else None)
        if unit not in replies:
            raise SeedRefused("The app reads a unit the donation holds no reply for.")
        asked.add(unit)
        try:
            return recompute.reading_of(replies[unit], DONATED_FORMAT)
        except Exception:  # noqa: BLE001 - a reply the current reader cannot read is incompatible, never a guess; never carry the reply into the message
            raise SeedRefused("A donated reply is not one the app reads.") from None

    vision.transcribe = stand_in
    try:
        yield asked
    finally:
        vision.transcribe = real


class DonatedReading:
    """The reading rebuilt from the replies a donation carried (specs/donate-raw-replies FR-14; plan P6): the app's own reader code (`vision.transcribe_preview` for a
    picture, `pdf_reader.complete_pdf` for a PDF) with `donated_vision` for the one model call, then the run's stage record and `publish`. It never reads a truth file:
    a donated case has none. `format` is the reading format every donated reply is read with."""
    format = DONATED_FORMAT

    def __init__(self, case):
        self.case = case

    def replies(self):
        """The case's donated replies, after the check that each was made with the prompt this code reads. Raises `SeedRefused` for another prompt version or a reply file
        the case no longer holds."""
        try:
            found = self.case.donated_replies()
        except (OSError, ValueError):
            raise SeedRefused("A donated reply is not there to read.") from None
        if found is not None and any(reply.prompt_version != READING_FORMATS[self.format] for reply in self.case.info.raw_replies.replies):
            raise SeedRefused("The donated replies were made with another prompt.")
        return found

    def publish(self, manager, document, base_url):
        replies = self.replies()
        rotation = self.case.info.raw_replies.clockwise_rotation if replies else 0
        config = VisionConfig(base_url=base_url, model=DONATED)
        run_id, folder, run = prepare(manager, document, config, rotation)
        keeper = reading_stages.ReplyKeeper(folder, run_id, config.model)
        with donated_vision(replies) as asked:
            if run["parser_version"] == PDF_VERSION:
                pdf_reader.complete_pdf(folder, config, run["blob_hash"], Work.detached(), keeper)
            else:
                vision.transcribe_preview(folder, config, Work.detached(), keeper)
        if asked != set(replies or ()):  # A reply for a unit the app did not read (region replies of a page it reads whole, or the reverse) is never read some other way.
            raise SeedRefused("The donated replies are for units the app does not read.")
        reading_stages.write_record(folder, run_id, run["parser_version"], keeper)
        publish(manager, run_id)
        return run_id


def extract(manager, document_id, run_id, timeout):
    """The app's own extraction of the published reading, waited for; the throwaway library holds its result."""
    manager.start_extraction(document_id, run_id)
    manager.future.result(timeout=timeout)


# --- The reasoning replay's case (plan P9.4, P9.5) -------------------------------------------------------------------------------------------------------------------

class Unscored(Exception):
    """A reasoning-replay case that is reported and not scored; `reason` is the index reason it carries and `at` the stage it names."""
    reason, at = "not_produced", "reasoning"


class NotInChain(Unscored):
    reason, at = "not_in_chain", "reasoning"


class NoIndex(Unscored):
    reason, at = "index_write_failed", "reasoning"


class Incompatible(Unscored):
    reason, at = "incompatible", "handoff"


class OriginalAbsent(Unscored):
    reason, at = "original_absent", "reasoning"


def check_original(case):
    """A reasoning replay copies the case's original (read-only) into a temporary workspace, so the original must be there: a case whose original is gone, or is a link out
    of the case's own folder, raises `OriginalAbsent` before any workspace is made and no request is sent (FR-09, E3)."""
    try:
        original = case.original
    except ValueError:
        raise OriginalAbsent from None
    if os.path.islink(original) or not under(os.path.realpath(original), os.path.realpath(case.folder)):
        raise OriginalAbsent


def current_handoff(reading):
    """The handoff of `reading` as the app builds it now (FR-08), in the plain form `handoff/handoff.json` holds, without its token count. The version and the lines
    and tables are looked up at call time, so a test's patch of `layout_context` reaches them as it reaches the app."""
    return json.loads(artifact_json(plain(handoff_of(layout_context.evidence_lines(reading), layout_context.context_tables(reading), layout_context.HANDOFF_VERSION))))


def seed_of(chain, variant, case, run_index, label):
    """The reading to seed for one baseline variant x case x repeat, after FR-08's check: the recomputed handoff must equal the handoff in use (the nearest `handoff`
    artifact along the chain). Raises `NoIndex`, `NotInChain` or `Incompatible` (a changed handoff or version, or a reading the current code no longer reads)."""
    if chain.first_index(variant, case.id, run_index) is None:
        raise NoIndex
    saved = chain.read(variant, case.id, run_index, "parser", None)
    in_use = chain.read(variant, case.id, run_index, "handoff", None)
    if saved is None or in_use is None:
        raise NotInChain
    try:
        reading = read_result(json.loads(saved))
        kept = json.loads(in_use)
        recomputed = current_handoff(reading)
    except Exception:  # noqa: BLE001 - a reading or handoff the current code cannot make or read is incompatible, never a guess
        raise Incompatible from None
    if not isinstance(kept, dict) or {key: value for key, value in kept.items() if key != "prompt_tokens"} != recomputed:
        raise Incompatible
    return SavedReading(saved, label)


class ReasonedCase(CaseCapture):
    """The artifacts of one `<baseline variant>+<reasoning candidate>` x case x repeat of a reasoning replay: the reasoning attempts and the final result it
    recomputed, and an index that refers to the stages before them as the baseline's (`from`). `from_library` copies the attempts out of the seeded library."""

    def __init__(self, run_folder, pair, variant, case, run_index, *, chain, base, identity, sampling, fmt):
        super().__init__(run_folder, pair, case, run_index, identity=identity, sampling=sampling, reading_format=fmt, mode="replay")
        self.chain, self.base, self.baseline = chain, base, variant
        self.units = [unit.model_dump(mode="json") for unit in base.units] if base else []
        if base:
            self.versions = {**base.versions.model_dump(), "extraction": EXTRACTION_VERSION}

    def from_library(self, manager, attempts):
        """Never raises: the extraction result and every attempt's request and reply, copied out before the library is deleted."""
        try:
            documents = manager.store.documents()["items"]
            if documents:
                self.read_extraction(manager, documents[0]["id"])
                self.reasoning(attempts)
        except Exception:  # noqa: BLE001
            pass

    def not_made(self, reason):
        """The reasoning and final artifacts this case could not make."""
        for stage in ("reasoning", "final"):
            self.stages[stage] = [missing(reason)]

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
            holder = self.chain.find(self.baseline, self.case.id, self.run_index, stage, key)
            listed.append({"unit": unit.unit, "status": "ran", "reason": None, "file": None, "bytes": None, "from": holder[0].name} if holder
                          else missing("not_in_chain", unit.unit))
        return listed

    def write_index(self):
        stages = {}
        for stage in stage_index.STAGES:
            listed = (self.stages[stage] or [missing("not_produced")]) if stage in ("reasoning", "final") else self.carried(stage)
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
