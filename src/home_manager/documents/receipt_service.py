"""Trusted coordinator for durable receipt runs and a bounded image preparation child."""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import uuid

from pydantic import ValidationError

from ..core.formats import TEXT_READERS, extension
from ..core.jobs import Cancelled, Work
from ..core.logs import log_failure
from ..core.paths import safe_path
from ..core.worker_limits import WorkerJob
from ..finance import pdf_import
from ..library.storage import Store, digest_file, now
from ..library.text_index import index_quietly
from ..models.model_client import resolve_identity
from ..models.vision import VISION_VERSION, VisionConfig, transcribe_preview
from . import reading_stages
from .grouping import Groups
from .page_converters import ConversionError, pages_of, reading_unavailable
from .pdf_layout import PDF_EVIDENCE_BYTES, PDF_PREVIEW_BYTES, PDF_RUN_RESERVATION
from .pdf_reader import GROUP_VERSION, GROUP_VERSIONS, LAYOUT_PDF_VERSIONS, PDF_VERSION, PDF_VERSIONS, PDFResult, combine_pages, complete_pdf, read_result
from .receipt_schema import ReceiptResult

log = logging.getLogger(__name__)

UNRESOLVED = object()


class ReceiptService:
    def __init__(self, store: Store):
        self.store = store
        self.root = safe_path(store.root / "extracted")
        self.root.mkdir(exist_ok=True)

    def folder(self, run_id):
        if not re.fullmatch(r"[a-f0-9]{32}", run_id):
            raise ValueError("Invalid parsing run ID.")
        return safe_path(self.root / run_id)

    def enqueue(self, document_id, digest=None, rotation=0, force=False, vision=None, identity=UNRESOLVED):
        """Reuse an in-flight run, or a completed one only for the same verified model identity."""
        document, selected = self.store.document_version(document_id, digest)
        if document.get("deleted_at"):
            raise ValueError("Restore the document from Trash before parsing it.")
        suffix = extension(document["relative_path"])
        if suffix not in TEXT_READERS:
            raise ValueError("Text extraction supports PNG, JPEG and PDF documents. CSV and Excel files use transaction import.")
        is_pdf = suffix == ".pdf"
        if rotation not in (0, 90, 180, 270):
            raise ValueError("Rotation must be 0, 90, 180 or 270 degrees clockwise.")
        vision = vision or VisionConfig()
        if not is_pdf and not vision.model:
            raise ValueError("Configure a local vision model in Settings before extracting text. OCR is no longer supported.")
        # An image that is a page of a combined document is read with the others, from the first page.
        pages = None if is_pdf or selected["hash"] != document["current_hash"] else Groups(self.store).pages(document_id)
        if pages is None and not is_pdf and Groups(self.store).of(document_id, ("confirmed",)):
            raise ValueError("This image is a page of a combined document. Read it from the combined document's first page.")
        if identity is UNRESOLVED:
            identity = resolve_identity(self.store, vision) if vision.model else None
        parser = PDF_VERSION if is_pdf else GROUP_VERSION if pages else VISION_VERSION
        options = json.dumps({"clockwise_rotation": rotation, "vision": vision.model_dump(), **({"pages": pages} if pages else {})}, sort_keys=True)
        with self.store.connection() as db:
            existing = db.execute("SELECT id,status,model_identity FROM parse_runs WHERE blob_hash=? AND parser_version=? AND options_json=? "
                                  "AND status IN ('queued','running','succeeded','partial') ORDER BY created_at DESC",
                                  (selected["hash"], parser, options)).fetchall()
            for row in existing:
                if row["status"] in ("queued", "running"):
                    return row["id"], False
                # No model configured (digital PDF) or the same identified weights; an
                # unidentifiable model never reuses a result merely because its ID matches.
                if not force and (row["model_identity"] == identity and (identity or not vision.model)):
                    return row["id"], False
            run_id = uuid.uuid4().hex
            db.execute("INSERT INTO parse_runs(id,blob_hash,parser_version,options_json,status,created_at,updated_at,model_identity) VALUES(?,?,?,?,'queued',?,?,?)",
                       (run_id, selected["hash"], parser, options, now(), now(), identity))
        return run_id, True

    def load(self, run_id):
        """The run's row as `get` returns it, and the reading it holds (None while it has no result)."""
        with self.store.connection() as db:
            row = db.execute("SELECT * FROM parse_runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise ValueError("Parsing run not found.")
        result = dict(row)
        result["options"] = json.loads(result.pop("options_json"))
        payload = result.pop("result_json")
        result["result"] = json.loads(payload) if payload else None
        evidence = None
        if result["result"]:
            evidence = read_result(result["result"])
            result["result"] = evidence.model_dump()
            result["result"]["lines"] = [line.model_dump() for line in evidence.lines]
            if isinstance(evidence, PDFResult):
                from .layout_context import viewer_context
                try:
                    result["result"]["layout_context"] = viewer_context(evidence)
                except ConversionError:
                    pass  # `get` has ~30 callers that never show the context; `view` is what refuses an unconvertible reading (docs/documents.md "Reading documents")
        result["model_runs"] = self.store.model_runs(run_id)
        return result, evidence

    def get(self, run_id):
        """The run as stored. It never refuses a reading for failing to convert; the context of an unconvertible PDF reading is left out."""
        return self.load(run_id)[0]

    def view(self, run_id):
        """`get`, for showing the reading: a reading that cannot be converted to the shared page is refused with a `ValueError` naming the stage."""
        result, evidence = self.load(run_id)
        if evidence is not None:
            try:
                pages_of(evidence)
            except ConversionError as exc:
                raise reading_unavailable(run_id, exc) from None
        return result

    def history(self, document_id, digest=None):
        """The version's readings, newest first. recorded_at: when the latest Record from that reading started, or None; the
        document page opens the reading recorded last, so a later reading that isn't recorded never hides the record."""
        _, selected = self.store.document_version(document_id, digest)
        with self.store.connection() as db:
            return [dict(row) for row in db.execute("SELECT id,blob_hash,parser_version,options_json,status,created_at,updated_at,error,"
                                                  "(SELECT max(e.created_at) FROM extraction_runs e WHERE e.parse_run_id=parse_runs.id) AS recorded_at "
                                                  "FROM parse_runs WHERE blob_hash=? ORDER BY created_at DESC", (selected["hash"],))]

    def state(self, run_id, status, error=None):
        with self.store.connection() as db:
            db.execute("UPDATE parse_runs SET status=?,error=?,updated_at=? WHERE id=?", (status, error, now(), run_id))

    def publish(self, run_id):
        run = self.get(run_id)
        folder = self.folder(run_id)
        if run["parser_version"] in (*PDF_VERSIONS, *GROUP_VERSIONS):
            path = safe_path(folder / "result.json")
            if path.stat().st_size > (PDF_EVIDENCE_BYTES if run["parser_version"] in LAYOUT_PDF_VERSIONS else 4 * 1024**2):
                raise ValueError("PDF evidence exceeds storage limits.")
            result = PDFResult.model_validate_json(path.read_bytes())
            if result.input_hash != run["blob_hash"] or result.parser_version != run["parser_version"] \
                    or (result.page_hashes or None) != run["options"].get("pages"):
                raise ValueError("Page evidence does not match preserved bytes.")
            if run["parser_version"] in LAYOUT_PDF_VERSIONS:
                from PIL import Image

                preview_bytes = 0
                for page in result.pages:
                    if page.layout is None:
                        raise ValueError("Current PDF evidence is missing its native layout capture.")
                    preview = safe_path(folder / f"page-{page.number}.png")
                    preview_bytes += preview.stat().st_size
                    if preview_bytes > PDF_PREVIEW_BYTES:
                        raise ValueError("PDF previews exceed storage limits.")
                    with Image.open(preview) as image:
                        if image.size != (page.layout.preview_width, page.layout.preview_height):
                            raise ValueError("PDF preview does not match its layout transform.")
            payload = result.model_dump()
            payload["lines"] = [line.model_dump() for line in result.lines]
            with self.store.connection() as db:
                db.execute("UPDATE parse_runs SET status='succeeded',result_json=?,updated_at=?,error=NULL WHERE id=?", (json.dumps(payload), now(), run_id))
            index_quietly(self.store, run_id)
            pdf_import.index_quietly(self.store, run_id)
            return
        result_path, preview = safe_path(folder / "result.json"), safe_path(folder / "preview.png")
        if result_path.stat().st_size > 4 * 1024**2 or preview.stat().st_size > 64 * 1024**2:
            raise ValueError("Parser output exceeds the configured limits.")
        result = ReceiptResult.model_validate_json(result_path.read_bytes())
        if (result.input_hash != run["blob_hash"] or result.clockwise_rotation != run["options"]["clockwise_rotation"]
                or result.parser_version != run["parser_version"]):
            raise ValueError("Parser output does not match the requested evidence/version.")
        has_text = bool(result.model_text) if result.transcription_method == "vision_model" else bool(result.blocks)
        status = "partial" if not has_text or any(issue.code in ("low_confidence_text", "code_decode_error", "unreadable_text") for issue in result.issues) else "succeeded"
        with self.store.connection() as db:
            db.execute("UPDATE parse_runs SET status=?,result_json=?,preview_hash=?,updated_at=?,error=NULL WHERE id=?",
                       (status, result.model_dump_json(), digest_file(preview), now(), run_id))
        index_quietly(self.store, run_id)

    def run(self, run_id, work=None, timeout=180):
        work = work or Work.detached()
        with reading_stages.active_run(run_id):
            try:
                work.check()
                run = self.get(run_id)
                artifact_bytes = sum(safe_path(path).stat().st_size for path in self.root.glob("*/*") if path.is_file())
                if artifact_bytes > 2 * 1024**3 - PDF_RUN_RESERVATION:
                    raise ValueError("Receipt extraction storage limit reached (2 GiB). No new parsing run was started.")
                folder = self.folder(run_id)
                folder.mkdir(exist_ok=True)
                source = self.store.blob_path(run["blob_hash"])
                if digest_file(source) != run["blob_hash"]:
                    raise ValueError("Preserved image failed its integrity check. No parsing was performed.")
                self.state(run_id, "running")
                # No API token, OAuth credentials or inherited proxy environment.
                env = {key: value for key, value in os.environ.items() if key.upper() in ("SYSTEMROOT", "WINDIR", "PATH", "COMSPEC")}
                env.update({"TEMP": str(folder), "TMP": str(folder), "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2"})
                vision = run["options"].get("vision")
                is_pdf = run["parser_version"] == PDF_VERSION
                if run["parser_version"] in PDF_VERSIONS and not is_pdf:
                    raise ValueError("Create a new PDF reading to use the current layout parser; historical results remain available.")
                if not is_pdf and (not vision or not vision.get("model")):
                    raise ValueError("This legacy run cannot be executed. Create a new run with a configured vision model.")
                vision = VisionConfig.model_validate(vision or {})
                identity = None
                if vision.model:
                    # Record the weights actually used, which may differ from those seen at enqueue.
                    identity = resolve_identity(self.store, vision)
                    with self.store.connection() as db:
                        db.execute("UPDATE parse_runs SET model_identity=? WHERE id=?", (identity, run_id))
                rotation = str(run["options"]["clockwise_rotation"])
                keeper = reading_stages.ReplyKeeper(folder, run_id, vision.model)
                if run["parser_version"] in GROUP_VERSIONS:
                    # A combined document: each page image is prepared by its own bounded child, then transcribed.
                    readings = []
                    for number, digest in enumerate(run["options"]["pages"], 1):
                        page_source = self.store.blob_path(digest)
                        if digest_file(page_source) != digest:
                            raise ValueError("A page of this combined document failed its integrity check. No parsing was performed.")
                        page = safe_path(folder / f"page-{number}")
                        page.mkdir(exist_ok=True)
                        self.child("home_manager.documents.receipt_worker", page_source, page, rotation, env, work, timeout)
                        with work.attribute("transcription", run_id, run["parser_version"], identity):
                            transcribe_preview(page, vision, work, keeper, number)
                        shutil.copyfile(page / "preview.png", folder / f"page-{number}.png")
                        readings.append(ReceiptResult.model_validate_json((page / "result.json").read_bytes()))
                    combine_pages(folder, run["options"]["pages"], readings)
                    work.check()
                    reading_stages.write_record(folder, run_id, run["parser_version"], keeper)
                    self.publish(run_id)
                    return
                self.child("home_manager.documents.pdf_reader" if is_pdf else "home_manager.documents.receipt_worker", source, folder, rotation, env, work, timeout)
                with work.attribute("transcription", run_id, run["parser_version"], identity):
                    if is_pdf:
                        complete_pdf(folder, vision, run["blob_hash"], work, keeper)
                    else:
                        transcribe_preview(folder, vision, work, keeper)
                work.check()  # A cancellation request always wins over late publication.
                reading_stages.write_record(folder, run_id, run["parser_version"], keeper)
                self.publish(run_id)
            except Cancelled as exc:
                self.state(run_id, "cancelled", str(exc))
                self.discard(run_id)
            except subprocess.TimeoutExpired:
                self.state(run_id, "failed", "Receipt parsing exceeded 180 seconds. Try an individual receipt or a smaller scan.")
                self.discard(run_id)
            except Exception as exc:
                log_failure(log, "text reading", exc, run=run_id)
                message = ("Parser/model output failed validation. No result was published." if isinstance(exc, ValidationError)
                           else str(exc) if isinstance(exc, ValueError)
                           else "Local receipt parsing failed. Check image integrity, available memory and disk access.")
                self.state(run_id, "failed", message[:1200])
                self.discard(run_id)

    def discard(self, run_id):
        """A run that did not publish keeps no raw replies or stage record: removed in the step that sets its status (docs/documents.md "Reading documents")."""
        try:
            folder = self.folder(run_id)
        except ValueError:
            return
        reading_stages.discard(folder, run_id)

    @staticmethod
    def child(module, source, folder, rotation, env, work, timeout):
        """Run one bounded reader child (image preparation or PDF pages) on one preserved file, into folder."""
        process = job = None
        try:
            process = subprocess.Popen([sys.executable, "-I", "-m", module, str(source), str(folder), rotation],
                                       stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       cwd=folder, env=env,
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            job = WorkerJob(process)
            with work.on_cancel(process.kill):  # Terminates only this run's bounded child.
                process.communicate(input=b"start\n", timeout=timeout)
            work.check()
            if process.returncode:
                error_file = safe_path(folder / "error.json")
                if error_file.exists() and error_file.stat().st_size < 8192:
                    raise ValueError(json.loads(error_file.read_text(encoding="utf-8"))["error"])
                raise ValueError("Receipt worker stopped before completion. Check dependencies and image size; retry or rotate the receipt.")
        finally:
            if job:
                job.close()
            if process and process.poll() is None:
                process.kill()
                process.wait(timeout=10)

    def recover(self):
        with self.store.connection() as db:
            interrupted = [row[0] for row in db.execute("SELECT id FROM parse_runs WHERE status IN ('queued','running')")]
        for run_id in interrupted:
            try:
                # The completed worker result is the durable commit intent.
                self.publish(run_id)
            except Exception as exc:
                log_failure(log, "text reading recovery", exc, run=run_id)
                self.state(run_id, "interrupted", "Parsing was interrupted. Previous completed runs remain available; select Parse receipt to retry.")

    def page_image(self, run_id, number):
        """One saved page preview, including native PDF pages from the layout parser."""
        run = self.get(run_id)
        if run["status"] not in ("succeeded", "partial") or not 1 <= number <= len((run["result"] or {}).get("pages", [])):
            raise ValueError("No such page in this reading.")
        path = safe_path(self.folder(run_id) / f"page-{number}.png")
        if not path.is_file():
            raise ValueError("This historical reading has no page preview. Read the preserved PDF again to create one.")
        return path

    def preview(self, run_id):
        run = self.get(run_id)
        if run["status"] not in ("succeeded", "partial"):
            raise ValueError("No completed image preview is available for this run.")
        path = safe_path(self.folder(run_id) / "preview.png")
        if digest_file(path) != run["preview_hash"]:
            raise ValueError("Receipt preview failed its integrity check.")
        return path
