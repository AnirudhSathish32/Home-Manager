"""SQLite inventory and crash-recoverable immutable capture publication."""

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
import uuid

from ..core.categories import LEGACY_CATEGORIES, RECEIPT_CATEGORIES
from ..core.folders import DOCUMENT_FOLDERS, JOB_SECTIONS, LIBRARY_FOLDERS, MONEY_FOLDERS, validate_folder
from ..core.logs import log_failure
from ..core.money import format_minor
from ..core.paths import DirectoryLock, PathError, path_key, safe_path
from .text_index import best_matches, match_expression, matching_runs

log = logging.getLogger(__name__)

TABLE_FILE = "(lower(relative_path) LIKE '%.csv' OR lower(relative_path) LIKE '%.xlsx')"
# Work filters over the library view: what each document needs next.
WORK_FILTERS = {
    "all": "1",
    "needs_text": f"text_run_id IS NULL AND NOT {TABLE_FILE}",
    # A read PDF stays ready after a PDF import: Record is still its next step (plan P5). A table file doesn't.
    "ready_for_ledger": f"(({TABLE_FILE} AND ledger_status IS NULL) OR (NOT {TABLE_FILE} AND text_run_id IS NOT NULL AND (ledger_status IS NULL OR ledger_status='imported')))",
    "needs_review": "ledger_status IN ('proposed','needs_review')",
    "failed": "(parse_status IN ('failed','interrupted') OR extraction_status IN ('failed','interrupted'))",
}
# The two stores over one library. New files arrive in the shared Inbox, which belongs to Documents with Unfiled.
SCOPE_FOLDERS = {"money": MONEY_FOLDERS, "documents": ["Inbox", "Unfiled", *DOCUMENT_FOLDERS]}
# Library orderings. "date" is the document's own date (purchase, period end, due or pay date).
DOCUMENT_SORTS = {
    "path": "relative_path",
    "name": "lower(coalesce(title,relative_path)),relative_path",
    "date": "document_date IS NULL,document_date DESC,relative_path",
    "added": "first_seen DESC,relative_path",
}
# Unified job history: every kind of durable work as (kind, id, status, started, finished, document, error).
# Readings that belong to a batch are listed through their batch, not one by one.
JOB_HISTORY = {
    "inbox_capture": "SELECT 'inbox_capture',id,status,created_at,updated_at,NULL,error FROM jobs",
    "text_batch": "SELECT 'text_batch',id,status,created_at,NULL,NULL,NULL FROM receipt_batches",
    "text_reading": "SELECT 'text_reading',p.id,p.status,p.created_at,p.updated_at,(SELECT o.id FROM occurrences o WHERE o.current_hash=p.blob_hash "
                    "ORDER BY o.id LIMIT 1),p.error FROM parse_runs p WHERE NOT EXISTS(SELECT 1 FROM receipt_batch_items i WHERE i.run_id=p.id)",
    "ledger_extraction": "SELECT 'ledger_extraction',id,status,created_at,updated_at,document_id,error FROM extraction_runs",
    "audit_analysis": "SELECT 'audit_analysis',r.id,r.status,r.created_at,r.updated_at,(SELECT o.id FROM occurrences o JOIN parse_runs p ON p.blob_hash=o.current_hash "
                      "WHERE p.id=r.parse_run_id ORDER BY o.id LIMIT 1),r.error FROM reasoning_runs r",
    "reconciliation": "SELECT 'reconciliation',CAST(id AS TEXT),status,started_at,finished_at,NULL,error FROM reconciliation_runs",
    "backup": "SELECT 'backup',id,status,started_at,finished_at,NULL,error FROM backups",
    "assistant": "SELECT 'assistant',id,status,created_at,updated_at,NULL,error FROM assistant_runs",
    "item_identification": "SELECT 'item_identification',x.id,x.status,x.created_at,x.updated_at,r.document_id,x.error FROM item_resolution_runs x "
                           "LEFT JOIN receipts r ON r.id=x.receipt_id",
    "checkin_text": "SELECT 'checkin_text',id,status,created_at,updated_at,NULL,error FROM checkin_runs",
    "warranty_lookup": "SELECT 'warranty_lookup',id,status,created_at,updated_at,NULL,error FROM warranty_runs",
    "tax_table_lookup": "SELECT 'tax_table_lookup',id,status,created_at,updated_at,NULL,error FROM tax_table_runs",
}
# Forward-only schema scripts; NNN_ prefixes match PRAGMA user_version.
# Same-directory snapshots taken before each schema upgrade. Recovery aids, not backups.
MIGRATION_COPY = re.compile(r"^inventory\.before-v(\d{1,4})\.sqlite3$")
KEEP_MIGRATION_COPIES = 2
MIGRATIONS = sorted((int(path.name[:3]), path) for path in (Path(__file__).parent / "migrations").glob("[0-9][0-9][0-9]_*.sql"))


def readable_database(path: Path) -> bool:
    """Opens read-only and passes SQLite's quick integrity check.

    immutable=1 reads only the file itself, so checking a snapshot never leaves -wal/-shm files beside it.
    Snapshots are complete SQLite backups with no pending write-ahead log.
    """
    try:
        db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            return db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            db.close()
    except sqlite3.Error:
        return False


class MigrationError(RuntimeError):
    """A schema upgrade that could not finish. Every script before `number` is kept; the database is at `version`."""

    def __init__(self, message, number=None, version=None, snapshot=None):
        super().__init__(message)
        self.number, self.version, self.snapshot = number, version, snapshot


def clear_shared_tax_review(copy):
    """Reset private donation consent only on a staged share or family snapshot."""
    if copy.execute("PRAGMA user_version").fetchone()[0] >= 88:
        with copy:
            copy.execute("PRAGMA secure_delete=ON")
            copy.execute("UPDATE receipts SET tax_revision=0,tax_confirmed_revision=NULL "
                         "WHERE tax_revision<>0 OR tax_confirmed_revision IS NOT NULL")


def reference_problems(db) -> Counter:
    """Rows whose foreign key points at nothing, counted per (table, parent)."""
    return Counter((row[0], row[2]) for row in db.execute("PRAGMA foreign_key_check"))


def apply_migrations(db, version, snapshot=None):
    """Run each schema script newer than version on an open connection, in order.

    Each script is its own transaction, so a failure keeps the scripts before it and the next start resumes.
    Foreign keys are off while scripts run, as SQLite's table-rebuild procedure requires: with them on, the
    DROP TABLE of a rebuild deletes every ON DELETE CASCADE child row. Instead, a step that leaves new broken
    references is rolled back before it commits.
    """
    enforced = db.execute("PRAGMA foreign_keys").fetchone()[0]
    db.execute("PRAGMA foreign_keys=OFF")  # Only takes effect outside a transaction, so never inside a script.
    try:
        _apply_migrations(db, version, snapshot)
    finally:
        db.execute(f"PRAGMA foreign_keys={'ON' if enforced else 'OFF'}")


def has_pdf_import_index(db):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='pdf_import_index'").fetchone() is not None


def pdf_import_index_is_072(db, script):
    """Whether the existing pdf_import_index is the table step 072 creates: its stored CREATE TABLE text equals the script's,
    whitespace aside. The first 071 created it with the same text."""
    created = re.search(r"CREATE TABLE pdf_import_index \(.*?\) STRICT", script, re.S)
    stored = db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name='pdf_import_index'").fetchone()
    return bool(created and stored) and " ".join(stored[0].split()) == " ".join(created[0].split())


def pdf_index_as_071(db, version):
    """A library that applied the PDF import index as step 071, before bill kinds took that number (commit a793fea): at
    version 71 with pdf_import_index but without the bill-kind columns. It still needs bill kinds' 071."""
    return version == 71 and has_pdf_import_index(db) and "bill_kind" not in {row[1] for row in db.execute("PRAGMA table_info(receipts)")}


def _apply_migrations(db, version, snapshot):
    if pdf_index_as_071(db, version):
        version = 70
    for number, script in MIGRATIONS:
        if version < number:
            log.info("schema upgrade step=%03d", number)
            try:
                before = reference_problems(db)
                # A library that applied the PDF import index as 071 already has its table and rows, also on a start after
                # bill kinds' 071 committed and 072 did not: 072 then only records its version.
                # Any other table by that name stops the upgrade rather than being taken for the index.
                text = script.read_text()
                if number == 72 and has_pdf_import_index(db):
                    if not pdf_import_index_is_072(db, text):
                        raise sqlite3.DatabaseError("A table named pdf_import_index exists but is not the PDF import index.")
                    text = f"PRAGMA user_version={number};"
                db.executescript("BEGIN IMMEDIATE;\n" + text)
                reached = db.execute("PRAGMA user_version").fetchone()[0]
                if reached != number:
                    raise sqlite3.DatabaseError(f"Upgrade step {number:03d} did not record its version.")
                broken = reference_problems(db) - before
                if broken:
                    raise sqlite3.IntegrityError(f"Upgrade step {number:03d} would leave {sum(broken.values())} broken references "
                                                 f"({', '.join(f'{table} -> {parent}' for table, parent in sorted(broken))}).")
                db.execute("COMMIT")
            except sqlite3.Error as exc:
                if db.in_transaction:
                    db.rollback()
                version = db.execute("PRAGMA user_version").fetchone()[0]
                log_failure(log, "schema upgrade", exc, step=f"{number:03d}", version=version)
                keep = f" The copy taken before upgrading is {snapshot.name}; keep it." if snapshot else ""
                raise MigrationError(f"The library upgrade stopped at step {number:03d}. Earlier steps were kept (the library is at version {version}), "
                                     f"and the next start tries again.{keep} Details are in the Home Manager log.",
                                     number, version, snapshot) from exc
            version = number


def prune_migration_copies(root: Path, current_version: int, keep=KEEP_MIGRATION_COPIES) -> list[str]:
    """Delete all but the newest pre-upgrade snapshots. Called only after the upgraded database opened.

    Only exact snapshot names directly in the store, for versions up to the current one, as plain
    files (no links or reparse points). Nothing is deleted unless the newest kept snapshot is
    readable, so a damaged recent copy never costs the older good ones. Failures are retried next start.
    """
    copies = []
    for path in root.iterdir():
        match = MIGRATION_COPY.match(path.name)
        if match and int(match[1]) <= current_version:
            try:
                if safe_path(path).is_file():
                    copies.append((int(match[1]), path))
            except PathError:
                continue
    copies.sort(reverse=True)
    if len(copies) <= keep or not readable_database(copies[0][1]):
        return []
    removed = []
    for _, path in copies[keep:]:
        try:
            path.unlink()
            removed.append(path.name)
            for suffix in ("-wal", "-shm", "-journal"):  # Left by opening a snapshot; useless without it.
                sidecar = path.with_name(path.name + suffix)
                if sidecar.is_file() and not sidecar.is_symlink():
                    sidecar.unlink()
        except OSError:
            continue  # In use or locked; the next start tries again.
    return removed


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest_file(path: Path) -> str:
    with open(safe_path(path), "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# Marks an Inbox path a filed document gave up (Store.publish): `|` can't be in a Windows file name, and the id keeps it unique.
RELEASED_PATH = "|released-d"


class Store:
    def __init__(self, root: Path):
        self.shared = threading.local()  # The connection of the transaction this thread is inside, if any (`transaction`).
        self.root = safe_path(root)
        marker = safe_path(root / ".home-manager-store")
        if root.exists() and any(root.iterdir()) and not marker.exists():
            raise PathError("Choose an empty managed-data folder or an existing Home Manager store.")
        if marker.exists() and marker.read_text(encoding="utf-8") != "home-manager-store-v1\n":
            raise PathError("Unrecognized managed-data store marker.")
        self.lock = DirectoryLock(root)
        try:
            marker.write_text("home-manager-store-v1\n", encoding="utf-8")
            self.work = safe_path(root / "work")
            self.originals = safe_path(root / "originals")
            self.work.mkdir(exist_ok=True)
            self.originals.mkdir(exist_ok=True)
            self.db_path = safe_path(root / "inventory.sqlite3")
            with self.connection() as db:
                db.execute("PRAGMA journal_mode=WAL")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                latest = MIGRATIONS[-1][0]
                if version not in range(latest + 1):
                    raise PathError("Unsupported inventory schema version.")
                backup = None
                if 0 < version < latest:
                    # A damaged database is never upgraded: the upgrade would build on it and hide the damage.
                    try:
                        healthy = db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
                    except sqlite3.DatabaseError:  # Damage bad enough that the check itself cannot run.
                        healthy = False
                    if not healthy:
                        log.error("schema upgrade refused: integrity check failed version=%s", version)
                        raise MigrationError("The library database failed its integrity check, so it was not upgraded. "
                                             "Restore a backup, or keep this folder unchanged and report the problem.", None, version)
                    # SQLite backup includes WAL content; never copy the live DB file.
                    # An existing copy is kept (it may predate an earlier, interrupted upgrade) unless it is unreadable.
                    backup = safe_path(root / f"inventory.before-v{latest}.sqlite3")
                    if backup.exists() and not readable_database(backup):
                        log.warning("replacing unreadable pre-upgrade copy version=%s", latest)
                        backup.unlink()
                    if not backup.exists():
                        target = sqlite3.connect(backup)
                        try:
                            db.backup(target)
                        finally:
                            target.close()
                apply_migrations(db, version, backup)
                if version < latest:
                    log.info("schema upgraded from=%s to=%s", version, latest)
            self.recover()
            prune_migration_copies(self.root, MIGRATIONS[-1][0])
            from .managed_library import ManagedLibrary
            self.library = ManagedLibrary(self)
            self.library.recover()
            from .trash import cleanup, queue_orphaned_checks
            # Exclusive library lock: no export can still own an unfinished archive.
            exports = safe_path(self.root / "Donations" / "exports")
            for pending in exports.glob(".donation-*.tmp"):
                if re.fullmatch(r"\.donation-[0-9a-f]{32}\.tmp", pending.name) and pending.is_file():
                    pending.unlink(missing_ok=True)
            queue_orphaned_checks(self)
            cleanup(self)
        except BaseException:
            self.lock.close()
            raise

    @contextmanager
    def connection(self):
        joined = getattr(self.shared, "db", None)
        if joined is not None:  # Inside `transaction`: the same connection, with its own all-or-nothing step inside the outer one.
            self.shared.depth += 1
            savepoint = f"step_{self.shared.depth}"
            joined.execute(f"SAVEPOINT {savepoint}")
            try:
                yield joined
            except BaseException:
                joined.execute(f"ROLLBACK TO {savepoint}")
                joined.execute(f"RELEASE {savepoint}")
                raise
            else:
                joined.execute(f"RELEASE {savepoint}")
            finally:
                self.shared.depth -= 1
            return
        safe_path(self.db_path)
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def transaction(self):
        """Everything this thread does through `connection()` inside the block is one transaction: it commits when the block ends and rolls back, leaving
        the database as it was, when the block raises (a nested `connection()` shares the connection, and keeps its own steps all-or-nothing). Joins the
        transaction already open on this thread. The write lock is taken first, so nothing else writes meanwhile."""
        if getattr(self.shared, "db", None) is not None:
            yield self.shared.db
            return
        safe_path(self.db_path)
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                self.shared.db, self.shared.depth = db, 0
                try:
                    yield db
                finally:
                    self.shared.db = None
        finally:
            db.close()

    def close(self):
        self.lock.close()

    def library_version(self):
        """Persistent revision: captures finishing between UI polls still refresh the library and badges."""
        with self.connection() as db:
            return db.execute("SELECT version FROM library_revision WHERE id=1").fetchone()[0]

    def blob_path(self, digest: str) -> Path:
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Invalid content hash.")
        return safe_path(self.originals / digest[:2] / (digest + ".blob"))

    def create_job(self, root: Path | None = None) -> str:
        """A capture job for Library/Inbox, or for a watched source folder (root) whose files are copied, never moved."""
        job = uuid.uuid4().hex
        with self.connection() as db:
            db.execute("INSERT INTO jobs(id,source_root,status,created_at,updated_at,error) VALUES (?, ?, 'queued', ?, ?, NULL)",
                       (job, path_key(root or self.library.inbox), now(), now()))
        return job

    def job_root(self, job: str) -> str:
        """The source_root key a job scans; its captures and missing-file checks stay inside it."""
        with self.connection() as db:
            return db.execute("SELECT source_root FROM jobs WHERE id=?", (job,)).fetchone()[0]

    # Watched source folders ----------------------------------------------------

    def sources(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM sources ORDER BY label COLLATE NOCASE, path COLLATE NOCASE")]

    def source(self, source_id: int):
        with self.connection() as db:
            row = db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        if row is None:
            raise ValueError("Watched folder not found.")
        return dict(row)

    def add_source(self, path: Path, label="", recursive=True):
        """path is already validated (a local folder outside the library and the app). Adding it again is an error."""
        with self.connection() as db:
            if db.execute("SELECT 1 FROM sources WHERE path_key=?", (path_key(path),)).fetchone():
                raise ValueError("That folder is already watched.")
            cursor = db.execute("INSERT INTO sources(path_key,path,label,recursive,enabled,created_at) VALUES(?,?,?,?,1,?)",
                                (path_key(path), str(path), label.strip()[:100], int(bool(recursive)), now()))
        return self.source(cursor.lastrowid)

    def update_source(self, source_id: int, **changes):
        allowed = {key: value for key, value in changes.items() if key in ("label", "recursive", "enabled") and value is not None}
        self.source(source_id)
        if "label" in allowed:
            allowed["label"] = str(allowed["label"]).strip()[:100]
        for key in ("recursive", "enabled"):
            if key in allowed:
                allowed[key] = int(bool(allowed[key]))
        if allowed:
            with self.connection() as db:
                db.execute(f"UPDATE sources SET {','.join(f'{key}=?' for key in allowed)} WHERE id=?", (*allowed.values(), source_id))
        return self.source(source_id)

    def remove_source(self, source_id: int):
        """Stop watching. Documents already captured from it stay in the library."""
        self.source(source_id)
        with self.connection() as db:
            db.execute("DELETE FROM sources WHERE id=?", (source_id,))

    def source_scanned(self, source_id: int, job: str):
        with self.connection() as db:
            db.execute("UPDATE sources SET last_scan_at=?,last_job=? WHERE id=?", (now(), job, source_id))

    def linked_documents(self, document_id: int):
        """Other documents found to be the same as this one, with where each was found."""
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT l.reason,l.status,o.id AS document_id,o.relative_path,o.source_root,o.source_kind,o.deleted_at "
                "FROM occurrence_links l JOIN occurrences o ON o.id=CASE WHEN l.occurrence_id=? THEN l.other_occurrence_id ELSE l.occurrence_id END "
                "WHERE (l.occurrence_id=? OR l.other_occurrence_id=?) AND l.status<>'rejected' ORDER BY o.id",
                (document_id, document_id, document_id))]

    @staticmethod
    def link_documents(db, first: int, second: int, reason: str, status="verified"):
        if first != second:
            db.execute("INSERT OR IGNORE INTO occurrence_links(occurrence_id,other_occurrence_id,reason,status,created_at) VALUES(?,?,?,?,?)",
                       (min(first, second), max(first, second), reason, status, now()))

    def job_state(self, job: str, status: str, error=None):
        with self.connection() as db:
            db.execute("UPDATE jobs SET status=?, updated_at=?, error=? WHERE id=?",
                       (status, now(), error, job))

    def event(self, job: str, relative: str, status: str, message: str, digest=None):
        with self.connection() as db:
            db.execute("INSERT INTO events(job_id,relative_path,status,message,hash,created_at) "
                       "VALUES(?,?,?,?,?,?)", (job, relative, status, message, digest, now()))
            db.execute("UPDATE jobs SET updated_at=? WHERE id=?", (now(), job))

    def observe(self, job: str, relative: str, status="present"):
        """What a scan saw at a path, for the document there. A document whose Inbox copy was filed away no longer holds the path:
        a file found there now is new until capture says otherwise (publish), so the filed document is left as it is."""
        with self.connection() as db:
            db.execute("UPDATE occurrences SET last_seen=?,last_job=?,source_status=? "
                       "WHERE source_root=(SELECT source_root FROM jobs WHERE id=?) AND path_key=? AND source_status<>'organized'",
                       (now(), job, status, job, path_key(relative)))

    def prepare(self, capture_id: str, job: str, relative: str, digest: str, size: int, mtime_ns: int):
        # Captures have no folder period (0), never an inferred financial date.
        with self.connection() as db:
            db.execute("INSERT INTO capture_intents SELECT ?,?,source_root,?,0,0,?,?,? FROM jobs WHERE id=?",
                       (capture_id, job, relative, digest, size, mtime_ns, job))

    def publish(self, capture_id: str) -> str:
        with self.connection() as db:
            row = db.execute("SELECT * FROM capture_intents WHERE id=?", (capture_id,)).fetchone()
        if row is None:
            raise ValueError("Capture intent not found.")
        item = dict(row)
        temp = safe_path(self.work / (capture_id + ".part"))
        final = self.blob_path(item["hash"])
        final.parent.mkdir(exist_ok=True)
        if not final.exists():
            if not temp.is_file() or temp.stat().st_size != item["size"] or digest_file(temp) != item["hash"]:
                raise OSError("Incomplete capture; scan Inbox again.")
            try:
                # Atomic publication without overwriting an existing immutable blob.
                os.link(temp, final)
            except FileExistsError:
                pass
        if final.stat().st_size != item["size"] or digest_file(final) != item["hash"]:
            raise OSError("Stored evidence failed its integrity check; restore the managed store from backup.")
        stamp = now()
        with self.connection() as db:
            duplicate = db.execute("SELECT 1 FROM blobs WHERE hash=?", (item["hash"],)).fetchone()
            db.execute("INSERT OR IGNORE INTO blobs VALUES(?,?,?)", (item["hash"], item["size"], stamp))
            previous = db.execute("SELECT o.id,o.current_hash,o.source_kind,o.source_status,j.created_at AS job_created FROM occurrences o "
                                  "JOIN jobs j ON j.id=o.last_job WHERE o.source_root=? AND o.path_key=?",
                                  (item["source_root"], path_key(item["relative_path"]))).fetchone()
            intent_job_date = db.execute("SELECT created_at FROM jobs WHERE id=?", (item["job_id"],)).fetchone()[0]
            if (previous and previous["source_kind"] == "inbox" and previous["source_status"] == "organized"
                    and previous["current_hash"] != item["hash"] and previous["job_created"] <= intent_job_date):
                # Other bytes under the name of an Inbox file already filed away are another document (banks name every download
                # alike), never its next version: the filed document gives up the Inbox path it no longer holds. A file changed
                # while still in the Inbox stays a version, and the same bytes dropped again stay one document (docs/documents.md
                # "The managed library", specs/inbox-document-identity FR-01 – FR-03). An older capture recovered after a newer
                # scan releases nothing: it is history (recovered_version, below).
                db.execute("UPDATE occurrences SET path_key=path_key||?||id WHERE id=?", (RELEASED_PATH, previous["id"]))
                previous = None
            if previous is None:
                # These bytes may be an earlier document filed from this name, dropped again: that document, unchanged. Nobody holds
                # the bare key here, either because it was just released or because its holder is gone (emptied from Trash).
                # A document in Trash is not found: the drop is a new one.
                released = path_key(item["relative_path"]) + RELEASED_PATH
                previous = db.execute("SELECT o.id,o.current_hash,o.source_kind,o.source_status,j.created_at AS job_created FROM occurrences o "
                                      "JOIN jobs j ON j.id=o.last_job WHERE o.source_root=? AND substr(o.path_key,1,?)=? AND o.current_hash=? "
                                      "AND o.deleted_at IS NULL ORDER BY o.id LIMIT 1", (item["source_root"], len(released), released, item["hash"])).fetchone()
                if previous and previous["job_created"] <= intent_job_date:  # Its file is at the path again, so the path is its own again.
                    db.execute("UPDATE occurrences SET path_key=? WHERE id=?", (path_key(item["relative_path"]), previous["id"]))
            if previous:
                occurrence = previous["id"]
                if previous["job_created"] > intent_job_date:
                    # A failed old publication may recover after a newer scan.
                    # Preserve it as history without rolling the current pointer back.
                    status = "recovered_version"
                else:
                    status = "unchanged" if previous["current_hash"] == item["hash"] else "new_version"
                    # A filed document dropped again unchanged is still filed: its Library copy is it (a family delivery has no
                    # Inbox copy to move, so nothing would mark it again), and the next other file under its name is another document.
                    kept = "organized" if status == "unchanged" and previous["source_status"] == "organized" else "present"
                    db.execute("UPDATE occurrences SET current_hash=?,source_status=?,last_seen=?,"
                               "last_job=?,relative_path=? WHERE id=?",
                               (item["hash"], kept, stamp, item["job_id"], item["relative_path"], occurrence))
            else:
                status = "duplicate" if duplicate else "captured"
                cursor = db.execute("INSERT INTO occurrences(source_root,path_key,relative_path,"
                                    "current_hash,first_seen,last_seen,last_job) VALUES(?,?,?,?,?,?,?)",
                                    (item["source_root"], path_key(item["relative_path"]), item["relative_path"],
                                     item["hash"], stamp, stamp, item["job_id"]))
                occurrence = cursor.lastrowid
                if duplicate:  # The same bytes at another path: one reading, and a visible link between the two.
                    for other in db.execute("SELECT id FROM occurrences WHERE current_hash=? AND id<>?", (item["hash"], occurrence)).fetchall():
                        self.link_documents(db, occurrence, other["id"], "same_bytes")
            db.execute("INSERT OR IGNORE INTO versions(occurrence_id,hash,captured_at,source_mtime_ns) VALUES(?,?,?,?)",
                       (occurrence, item["hash"], stamp, item["source_mtime_ns"]))
            if item["source_root"] == path_key(self.root / "Library" / "Inbox"):
                db.execute("UPDATE occurrences SET source_kind='inbox' WHERE id=?", (occurrence,))
            db.execute("INSERT INTO events(job_id,relative_path,status,message,hash,created_at) VALUES(?,?,?,?,?,?)",
                       (item["job_id"], item["relative_path"], status,
                        "Bytes preserved. Content parsing is a separate operation.", item["hash"], stamp))
            db.execute("DELETE FROM capture_intents WHERE id=?", (capture_id,))
            db.execute("UPDATE jobs SET updated_at=? WHERE id=?", (stamp, item["job_id"]))
        # A crash here leaves only an expendable internal temporary hard link.
        temp.unlink(missing_ok=True)
        return status

    def import_document(self, name: str, data: bytes) -> tuple[int, str]:
        """Preserve a document that arrives with its record already confirmed (a family delivery): the same capture intent,
        publication and filing as an Inbox scan, from bytes instead of an Inbox file, with no model work queued.
        Returns (document id, content hash)."""
        digest = hashlib.sha256(data).hexdigest()
        job, capture_id = self.create_job(), uuid.uuid4().hex
        temp = safe_path(self.work / (capture_id + ".part"))
        with open(temp, "xb") as writer:
            writer.write(data)
            writer.flush()
            os.fsync(writer.fileno())
        self.prepare(capture_id, job, name, digest, len(data), 0)
        self.publish(capture_id)
        self.job_state(job, "completed")
        self.organization_state(job, "not_needed", "Arrived from the family with its record; nothing to read.")
        with self.connection() as db:
            document_id = db.execute("SELECT id FROM occurrences WHERE source_root=? AND path_key=?",
                                     (path_key(self.library.inbox), path_key(name))).fetchone()[0]
        try:
            self.library.ensure_capture(name, digest)
        except (ValueError, OSError, RuntimeError):
            pass  # The preserved copy is safe; the library shows it in Unfiled until it is filed.
        return document_id, digest

    def recover(self):
        with self.connection() as db:
            intents = [dict(row) for row in db.execute("SELECT * FROM capture_intents")]
        for item in intents:
            try:
                self.publish(item["id"])
            except (OSError, ValueError) as exc:
                self.event(item["job_id"], item["relative_path"], "recovery_failed", str(exc))
                # Retain failed intent and staged bytes for inspection/retry.
        with self.connection() as db:
            db.execute("UPDATE jobs SET status='interrupted',updated_at=?,error=? "
                       "WHERE status IN ('queued','running')",
                       (now(), "Previous process stopped. Preserved captures recovered where possible; run a new scan."))
            pending = {row[0] for row in db.execute("SELECT id FROM capture_intents")}
            db.execute("UPDATE jobs SET organization_status='interrupted', organization_message='Text extraction was interrupted. Use Extract text from all images to retry.' WHERE organization_status IN ('queued','running')")
        # Only generated, unreferenced staging files; never touch user input.
        for temp in self.work.glob("*.part"):
            if len(temp.stem) == 32 and all(c in "0123456789abcdef" for c in temp.stem) and temp.stem not in pending:
                safe_path(temp).unlink()

    def mark_missing(self, job: str):
        # Only inside the job's own root: a file gone from a watched folder is noted, and its library copy stays.
        clauses, params = ["source_root=?", "last_job<>?", "source_status NOT IN ('missing','organized')"], [self.job_root(job), job]
        with self.connection() as db:
            rows = list(db.execute("SELECT id,relative_path,current_hash FROM occurrences WHERE " + " AND ".join(clauses), params))
            for row in rows:
                db.execute("UPDATE occurrences SET source_status='missing' WHERE id=?", (row["id"],))
                db.execute("INSERT INTO events(job_id,relative_path,status,message,hash,created_at) VALUES(?,?,?,?,?,?)",
                           (job, row["relative_path"], "missing", "Not found in this scan. Preserved copies and versions retained.", row["current_hash"], now()))

    def jobs(self, limit=50):
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,))]

    def job_history(self, limit=50, kinds=None):
        """Recent work of every kind, newest first, in one query."""
        kinds = kinds or list(JOB_HISTORY)
        if any(kind not in JOB_HISTORY for kind in kinds):
            raise ValueError("Unknown job kind.")
        query = " UNION ALL ".join(JOB_HISTORY[kind] for kind in kinds)
        columns = ("kind", "id", "status", "started_at", "finished_at", "document_id", "error")
        with self.connection() as db:
            rows = db.execute(f"SELECT * FROM ({query}) ORDER BY 4 DESC LIMIT :limit", {"limit": limit})
            return [dict(zip(columns, row)) for row in rows]

    def job(self, job: str):
        with self.connection() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
            if row is None:
                return None
            result = dict(row)
            result["counts"] = {r[0]: r[1] for r in db.execute("SELECT status,count(*) FROM events WHERE job_id=? GROUP BY status", (job,))}
            return result

    def events(self, job: str, offset=0, limit=100):
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM events WHERE job_id=? ORDER BY id LIMIT ? OFFSET ?", (job, limit, offset))]

    def library_query(self):
        return ("WITH raw_library AS (SELECT o.*,b.size,m.relative_path AS managed_path,m.reason AS organization_reason,"
                "(SELECT i.status FROM managed_organization_intents i WHERE i.document_id=o.id AND i.blob_hash=o.current_hash ORDER BY i.created_at DESC LIMIT 1) AS managed_status,"
                "(SELECT i.error FROM managed_organization_intents i WHERE i.document_id=o.id AND i.blob_hash=o.current_hash ORDER BY i.created_at DESC LIMIT 1) AS managed_error,"
                "(SELECT count(*) FROM versions v WHERE v.occurrence_id=o.id) AS version_count,"
                # Naming parts, joined in the library view below as "Merchant - Location - Description".
                "(SELECT d.description FROM document_descriptions d WHERE d.document_id=o.id) AS user_description,"
                "(SELECT r.location FROM receipts r WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected' ORDER BY r.segment LIMIT 1) AS location,"
                "(SELECT r.description FROM receipts r WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected' ORDER BY r.segment LIMIT 1) AS model_description,"
                # A file holding several receipts (docs/documents.md): how many it records.
                "(SELECT count(*) FROM receipts r WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected') AS receipt_count,"
                # Several images as one document (documents/grouping.py): a later page names its first page and is not listed;
                # the first page counts the document's pages.
                "(SELECT l.occurrence_id FROM document_group_pages p JOIN document_groups g ON g.id=p.group_id AND g.status='confirmed' "
                "JOIN document_group_pages l ON l.group_id=g.id AND l.page_no=1 WHERE p.occurrence_id=o.id AND p.page_no>1) AS grouped_under,"
                "(SELECT count(*) FROM document_group_pages p JOIN document_groups g ON g.id=p.group_id AND g.status='confirmed' "
                "WHERE g.id=(SELECT f.group_id FROM document_group_pages f JOIN document_groups h ON h.id=f.group_id AND h.status='confirmed' "
                "WHERE f.occurrence_id=o.id AND f.page_no=1)) AS page_count,"
                # Jobs: the employer folder and section a document is filed under, its printed name, and a pay stub's date.
                "(SELECT f.employer_id FROM job_filings f WHERE f.document_id=o.id AND f.blob_hash=o.current_hash) AS employer_id,"
                "(SELECT e.name FROM job_filings f JOIN employers e ON e.id=f.employer_id WHERE f.document_id=o.id AND f.blob_hash=o.current_hash) AS employer,"
                "(SELECT f.section FROM job_filings f WHERE f.document_id=o.id AND f.blob_hash=o.current_hash) AS job_section,"
                "(SELECT f.title FROM job_filings f WHERE f.document_id=o.id AND f.blob_hash=o.current_hash) AS job_title,"
                "(SELECT min(i.pay_date) FROM income_records i WHERE i.blob_hash=o.current_hash AND i.review_status<>'rejected') AS pay_date,"
                "coalesce((SELECT m.canonical_name FROM receipts r JOIN merchants m ON m.id=r.merchant_id WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected' ORDER BY r.segment LIMIT 1),"
                "(SELECT a.institution FROM statements s JOIN accounts a ON a.id=s.account_id WHERE s.blob_hash=o.current_hash AND s.review_status<>'rejected'),"
                "(SELECT m.canonical_name FROM income_records i JOIN merchants m ON m.id=i.payer_merchant_id WHERE i.blob_hash=o.current_hash AND i.review_status<>'rejected' "
                "ORDER BY i.segment LIMIT 1)) AS merchant,"
                # A statement is named by its account: the institution and the last four (docs/documents.md "Browsing the library").
                "(SELECT trim(a.institution||coalesce(' '||a.account_last_four,'')) FROM statements s JOIN accounts a ON a.id=s.account_id "
                "WHERE s.blob_hash=o.current_hash AND s.review_status<>'rejected') AS statement_name,"
                "coalesce(m.folder,(SELECT f.folder FROM document_folders f WHERE f.document_id=o.id AND f.blob_hash=o.current_hash),"
                "(SELECT r.result_folder FROM organization_runs r WHERE r.document_id=o.id AND r.blob_hash=o.current_hash "
                "AND r.status='succeeded' ORDER BY r.created_at DESC LIMIT 1),"
                "(SELECT json_extract(p.result_json,'$.folder') FROM parse_runs p WHERE p.blob_hash=o.current_hash "
                "AND p.status IN ('succeeded','partial') AND json_extract(p.result_json,'$.folder') IS NOT NULL "
                "ORDER BY p.created_at DESC LIMIT 1),'Unfiled') AS stored_folder,"
                "(SELECT p.status FROM parse_runs p WHERE p.blob_hash=o.current_hash ORDER BY p.created_at DESC LIMIT 1) AS parse_status,"
                "(SELECT p.id FROM parse_runs p WHERE p.blob_hash=o.current_hash AND p.status IN ('succeeded','partial') "
                "AND p.parser_version<>'receipt-ocr-v1' ORDER BY p.created_at DESC LIMIT 1) AS text_run_id,"
                "(SELECT r.status FROM reasoning_runs r JOIN parse_runs p ON p.id=r.parse_run_id WHERE p.blob_hash=o.current_hash "
                "ORDER BY r.created_at DESC LIMIT 1) AS analysis_status,"
                "(SELECT e.status FROM extraction_runs e JOIN parse_runs p ON p.id=e.parse_run_id WHERE e.document_id=o.id "
                "AND p.blob_hash=o.current_hash ORDER BY e.created_at DESC LIMIT 1) AS extraction_status,"
                "coalesce((SELECT CASE WHEN count(*)=1 THEN max(total_minor) END FROM receipts WHERE blob_hash=o.current_hash AND review_status<>'rejected'),"
                "(SELECT CASE WHEN count(*)=1 THEN max(net_pay_minor) END FROM income_records WHERE blob_hash=o.current_hash AND review_status<>'rejected'),"
                "(SELECT coalesce(closing_balance_minor,statement_balance_minor) FROM statements WHERE blob_hash=o.current_hash)) AS ledger_amount_minor,"
                "coalesce((SELECT CASE WHEN count(*)=1 THEN max(currency) END FROM receipts WHERE blob_hash=o.current_hash AND review_status<>'rejected'),"
                "(SELECT CASE WHEN count(*)=1 THEN max(currency) END FROM income_records WHERE blob_hash=o.current_hash AND review_status<>'rejected'),"
                "(SELECT currency FROM statements WHERE blob_hash=o.current_hash)) AS ledger_currency,"
                # A bill is a receipt with document_kind 'bill' (docs/money.md "Bills and their lines"): its tag, due date and period.
                "(SELECT r.document_kind FROM receipts r WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected' AND r.document_kind='bill' ORDER BY r.segment LIMIT 1) AS ledger_kind,"
                "(SELECT r.due_date FROM receipts r WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected' AND r.document_kind='bill' ORDER BY r.segment LIMIT 1) AS due_date,"
                "(SELECT r.period_start FROM receipts r WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected' AND r.document_kind='bill' ORDER BY r.segment LIMIT 1) AS bill_period_start,"
                "(SELECT r.period_end FROM receipts r WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected' AND r.document_kind='bill' ORDER BY r.segment LIMIT 1) AS bill_period_end,"
                # Review state of the ledger record published from this version, or 'imported' for CSV/XLSX.
                "coalesce((SELECT review_status FROM receipts WHERE blob_hash=o.current_hash ORDER BY CASE review_status WHEN 'needs_review' THEN 0 "
                "WHEN 'proposed' THEN 1 WHEN 'verified' THEN 2 ELSE 3 END LIMIT 1),(SELECT review_status FROM statements WHERE blob_hash=o.current_hash),"
                "(SELECT review_status FROM income_records WHERE blob_hash=o.current_hash ORDER BY CASE review_status WHEN 'needs_review' THEN 0 "
                "WHEN 'proposed' THEN 1 WHEN 'verified' THEN 2 ELSE 3 END LIMIT 1),"
                "(SELECT CASE WHEN count(*)>0 THEN 'imported' END FROM transaction_imports i WHERE i.blob_hash=o.current_hash),"
                "(SELECT CASE WHEN e.status='succeeded' AND (e.publication_json IS NULL OR e.publication_json='null') THEN 'not_tracked' END "
                "FROM extraction_runs e JOIN parse_runs p ON p.id=e.parse_run_id WHERE e.document_id=o.id AND p.blob_hash=o.current_hash "
                "ORDER BY e.created_at DESC,e.rowid DESC LIMIT 1)) AS ledger_status,"
                # The document's own date from its ledger record, for display, filtering and sorting.
                "coalesce((SELECT min(purchase_date) FROM receipts WHERE blob_hash=o.current_hash AND review_status<>'rejected'),(SELECT period_end FROM statements WHERE blob_hash=o.current_hash),"
                "(SELECT min(pay_date) FROM income_records WHERE blob_hash=o.current_hash AND review_status<>'rejected')) AS document_date,"
                # The spending categories of the receipt recorded from this version, as ',dining,groceries,': the Receipts folder's
                # subfolders. A receipt with categorised items is in each of its items' categories, else in the receipt's own.
                "(SELECT group_concat(categories,'') FROM (SELECT ','||coalesce((SELECT group_concat(category) FROM (SELECT DISTINCT s.category FROM category_splits s "
                "WHERE s.receipt_id=r.id AND s.transaction_id IS NULL AND s.amount_minor<>0)),coalesce(r.category,'uncategorized'))||',' AS categories FROM receipts r "
                "WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected' ORDER BY r.segment)) AS receipt_categories,"
                # A receipt that gives money back or also buys: its tag (finance/ledger.py SALE_LABEL_SQL, docs/money.md "Returns").
                "(SELECT CASE WHEN EXISTS(SELECT 1 FROM receipt_items i WHERE i.receipt_id=r.id AND i.line_total_minor<0) "
                "AND EXISTS(SELECT 1 FROM receipt_items i WHERE i.receipt_id=r.id AND i.line_total_minor>0) THEN 'Exchange' WHEN r.total_minor<0 THEN 'Return' END "
                "FROM receipts r WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected' ORDER BY r.segment LIMIT 1) AS sale_label,"
                # Reconciliation of the record published from this version: a receipt's or bill's match to the transaction that
                # paid it, or a pay stub's to its deposit. NULL where reconciliation does not apply.
                "coalesce((SELECT state FROM (SELECT CASE WHEN EXISTS(SELECT 1 FROM transaction_receipt_links l WHERE l.receipt_id=r.id AND l.review_status='verified') THEN 'matched' "
                "WHEN EXISTS(SELECT 1 FROM transaction_receipt_links l WHERE l.receipt_id=r.id AND l.review_status='proposed') THEN 'proposed' "
                "WHEN EXISTS(SELECT 1 FROM reconciliation_issues i WHERE i.record_type='receipt' AND i.record_id=r.id AND i.status='open') THEN 'ambiguous' "
                "ELSE 'unmatched' END AS state FROM receipts r WHERE r.blob_hash=o.current_hash AND r.review_status<>'rejected') "
                "ORDER BY CASE state WHEN 'ambiguous' THEN 0 WHEN 'unmatched' THEN 1 WHEN 'proposed' THEN 2 ELSE 3 END LIMIT 1),"
                "(SELECT state FROM (SELECT CASE WHEN EXISTS(SELECT 1 FROM transaction_income_links l WHERE l.income_record_id=i.id AND l.review_status='verified') THEN 'matched' "
                "WHEN EXISTS(SELECT 1 FROM transaction_income_links l WHERE l.income_record_id=i.id AND l.review_status='proposed') THEN 'proposed' "
                "WHEN EXISTS(SELECT 1 FROM reconciliation_issues x WHERE x.record_type='income_record' AND x.record_id=i.id AND x.status='open') THEN 'ambiguous' "
                "END AS state FROM income_records i WHERE i.blob_hash=o.current_hash AND i.review_status<>'rejected') "
                # A stub with no deposit has no state, which is the worst of a file's stubs after an ambiguous one.
                "ORDER BY CASE WHEN state='ambiguous' THEN 0 WHEN state IS NULL THEN 1 WHEN state='proposed' THEN 2 ELSE 3 END LIMIT 1)) AS reconciliation_status "
                "FROM occurrences o JOIN blobs b ON b.hash=o.current_hash LEFT JOIN managed_files m ON m.document_id=o.id AND m.blob_hash=o.current_hash), "
                # An AI description that merely restates the merchant or location (saved before extraction checked
                # for this) is left out of the title; the user's own description is always shown as written.
                "described AS (SELECT r.*,coalesce(r.user_description,CASE WHEN "
                # instr() is NULL when the merchant or location is missing, which keeps the description.
                "instr(upper(r.merchant),upper(r.model_description))>0 OR instr(upper(r.model_description),upper(r.merchant))>0 "
                "OR instr(upper(r.location),upper(r.model_description))>0 OR instr(upper(r.model_description),upper(r.location))>0 "
                "THEN NULL ELSE r.model_description END) AS shown_description FROM raw_library r), "
                "library AS (SELECT r.*,coalesce(a.folder,'Unfiled') AS folder,r.shown_description AS description,"
                "CASE WHEN r.user_description IS NOT NULL THEN 'user' WHEN r.shown_description IS NOT NULL THEN 'model' END AS description_source,"
                # A pay stub is titled by its date, a job document by its printed name and a statement by its account; your own
                # description follows any of them.
                "CASE WHEN r.pay_date IS NOT NULL THEN 'Paystub '||strftime('%m/%d/%Y',r.pay_date)||coalesce(' - '||r.user_description,'') "
                "WHEN r.job_title IS NOT NULL THEN r.job_title||coalesce(' - '||r.user_description,'') "
                "WHEN r.statement_name IS NOT NULL THEN r.statement_name||coalesce(' - '||r.user_description,'') "
                "ELSE nullif(substr(coalesce(' - '||r.merchant||CASE WHEN r.receipt_count>1 THEN ' + '||(r.receipt_count-1)||' more' ELSE '' END,'')||coalesce(' - '||r.location,'')||coalesce(' - '||r.shown_description,''),4),'') END AS title,"
                "CASE WHEN coalesce(a.folder,'Unfiled')='Unfiled' THEN r.organization_reason END AS unfiled_reason "
                "FROM described r LEFT JOIN folder_aliases a ON a.old_folder=r.stored_folder) ")

    @staticmethod
    def display_amount(row):
        # Exact display text; the browser never formats money.
        row["ledger_amount"] = format_minor(row["ledger_amount_minor"], row["ledger_currency"]) if row["ledger_amount_minor"] is not None else None
        return row

    @staticmethod
    def scope_clause(scope):
        """SQL restricting library rows to one store's folders, or nothing for the whole library."""
        if scope is None:
            return "", []
        if scope not in SCOPE_FOLDERS:
            raise ValueError("Unknown library section.")
        return f" AND folder IN ({','.join('?' * len(SCOPE_FOLDERS[scope]))})", list(SCOPE_FOLDERS[scope])

    def documents(self, offset=0, limit=100, folder="all", status="all", query=None, sort="path", date_from=None, date_to=None, category=None,
                  scope=None, employer=None, section=None):
        if sort not in DOCUMENT_SORTS:
            raise ValueError("Unknown document sort order.")
        # A later page of a combined document is shown through its first page, never as a document of its own.
        clause, params = "deleted_at IS NULL AND grouped_under IS NULL", []
        if folder == "trash":
            clause = "deleted_at IS NOT NULL AND grouped_under IS NULL"
        elif folder in LIBRARY_FOLDERS:
            clause += " AND folder=?"
            params.append(folder)
        elif folder != "all":
            raise ValueError("Unknown library folder.")
        scoped, scope_params = self.scope_clause(scope)
        clause, params = clause + scoped, params + scope_params
        if category is not None:
            if category not in (*RECEIPT_CATEGORIES, *LEGACY_CATEGORIES, "uncategorized"):
                raise ValueError("Unknown receipt category.")
            clause += " AND instr(receipt_categories,?)>0"
            params.append(f",{category},")
        if employer is not None:
            clause += " AND employer_id=?"
            params.append(int(employer))
        if section is not None:
            if section not in JOB_SECTIONS:
                raise ValueError("Unknown job section.")
            clause += " AND job_section=?"
            params.append(section)
        if status not in WORK_FILTERS:
            raise ValueError("Unknown document filter.")
        if status != "all":
            clause += " AND " + WORK_FILTERS[status]
        expression = match_expression(query) if query else None
        if query:
            # The name, merchant or file name, or words anywhere in the document's text (docs/documents.md "Searching document text").
            words, word_params = matching_runs(expression) if expression else ("SELECT NULL WHERE 0", [])
            clause += (" AND (lower(coalesce(title,'')) LIKE ? ESCAPE '\\' OR lower(coalesce(merchant,'')) LIKE ? ESCAPE '\\' "
                       f"OR lower(relative_path) LIKE ? ESCAPE '\\' OR text_run_id IN ({words}))")
            pattern = "%" + query.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            params += [pattern, pattern, pattern, *word_params]
        for bound, operator in ((date_from, ">="), (date_to, "<=")):
            if bound:
                clause += f" AND document_date{operator}?"
                params.append(bound)
        with self.connection() as db:
            total = db.execute(self.library_query() + "SELECT count(*) FROM library WHERE " + clause, params).fetchone()[0]
            rows = [dict(row) for row in db.execute(self.library_query() + "SELECT * FROM library WHERE " + clause + f" ORDER BY {DOCUMENT_SORTS[sort]} LIMIT ? OFFSET ?",
                                                    [*params, limit, offset])]
            # Where the words are in the text: the best passage, to show and to open the transcription at.
            found = best_matches(db, expression, [row["text_run_id"] for row in rows]) if expression else {}
        for row in rows:
            row["match"] = found.get(row["text_run_id"])
        return {"total": total, "items": [self.display_amount(row) for row in rows]}

    def import_candidates(self, refusal, limit=500):
        """The documents the Import picker offers, newest first: ready CSV/XLSX files and PDFs whose current reading has a transactions
        table (pdf_import_index) and that `refusal(db, hash)` does not refuse. A PDF already recorded as a statement stays listed:
        import is still offered after Record (specs/account-import-pdf FR-18). Everything is filtered before the cap, so a CSV is
        never hidden behind PDFs. Each item has import_kind: csv, xlsx or pdf."""
        clause = (f"deleted_at IS NULL AND grouped_under IS NULL AND (({TABLE_FILE} AND {WORK_FILTERS['ready_for_ledger']}) OR "
                  "(lower(relative_path) LIKE '%.pdf' AND text_run_id IN (SELECT parse_run_id FROM pdf_import_index WHERE transactions_tables>0)))")
        items = []
        with self.connection() as db:
            for row in db.execute(self.library_query() + "SELECT * FROM library WHERE " + clause + f" ORDER BY {DOCUMENT_SORTS['added']}"):
                kind = row["relative_path"].lower().rsplit(".", 1)[-1]
                if kind == "pdf" and refusal(db, row["current_hash"]):
                    continue
                items.append({**self.display_amount(dict(row)), "import_kind": kind})
                if len(items) >= limit:
                    break
        return items

    def document(self, document_id: int):
        """One library row (including Trash), shaped like a documents() item."""
        with self.connection() as db:
            row = db.execute(self.library_query() + "SELECT * FROM library WHERE id=?", (document_id,)).fetchone()
        if row is None:
            raise ValueError("Document not found.")
        result = self.display_amount(dict(row))
        result["links"] = self.linked_documents(document_id)
        return result

    def set_description(self, document_id: int, description: str | None):
        """The user's own description (the last part of the title); None or blank returns to the model's."""
        self.document(document_id)  # Only documents in this library.
        text = " ".join((description or "").split())
        if len(text) > 60:
            raise ValueError("Keep the description to 60 characters or fewer.")
        with self.connection() as db:
            if text:
                db.execute("INSERT INTO document_descriptions VALUES(?,?,?) ON CONFLICT(document_id) DO UPDATE SET description=excluded.description,updated_at=excluded.updated_at",
                           (document_id, text, now()))
            else:
                db.execute("DELETE FROM document_descriptions WHERE document_id=?", (document_id,))
        return self.document(document_id)

    def folders(self, scope=None):
        """Folder counts. With a scope (money or documents), the listed folders, "all", Trash and the work
        filters cover that store; per-folder counts always cover the whole library."""
        scoped, scope_params = self.scope_clause(scope)
        with self.connection() as db:
            rows = db.execute(self.library_query() + "SELECT folder,deleted_at IS NOT NULL AS trashed,count(*) AS count FROM library "
                              "WHERE grouped_under IS NULL GROUP BY folder,trashed").fetchall()
            work = {name: db.execute(self.library_query() + f"SELECT count(*) FROM library WHERE deleted_at IS NULL AND grouped_under IS NULL AND {condition}{scoped}",
                                     scope_params).fetchone()[0]
                    for name, condition in WORK_FILTERS.items() if name != "all"}
            categories = Counter(name for (names,) in db.execute(self.library_query() + "SELECT receipt_categories FROM library WHERE deleted_at IS NULL "
                                                                 "AND folder='Receipts' AND receipt_categories IS NOT NULL")
                                 for name in names.strip(",").split(","))
            filed = {(row[0], row[1]): row[2] for row in db.execute(self.library_query() + "SELECT employer_id,job_section,count(*) FROM library "
                                                                     "WHERE deleted_at IS NULL AND folder='Jobs' AND employer_id IS NOT NULL GROUP BY 1,2")}
            # Every employer is listed, a new one with nothing filed yet too, each with both sections.
            jobs = [{"id": row["id"], "name": row["name"], "folder": row["folder_name"],
                     "sections": {section: filed.get((row["id"], section), 0) for section in JOB_SECTIONS},
                     "total": sum(filed.get((row["id"], section), 0) for section in JOB_SECTIONS)}
                    for row in db.execute("SELECT * FROM employers ORDER BY name COLLATE NOCASE")]
        listed = SCOPE_FOLDERS.get(scope, LIBRARY_FOLDERS)
        counts = {folder: 0 for folder in ["all", "trash", *LIBRARY_FOLDERS]}
        for row in rows:
            if row["trashed"]:
                counts["trash"] += row["count"] if row["folder"] in listed else 0
            else:
                counts["all"] += row["count"] if row["folder"] in listed else 0
                counts[row["folder"]] += row["count"]
        # Every category is listed, empty ones too, so the subfolders stay in a fixed order.
        receipt_categories = [{"category": name, "count": categories.get(name, 0)} for name in (*RECEIPT_CATEGORIES, "uncategorized")]
        # A retired category is listed only while receipts still await re-sorting into the current list; never offered as a choice.
        receipt_categories += [{"category": name, "count": categories[name], "legacy": True} for name in LEGACY_CATEGORIES if categories.get(name)]
        # Every folder a document can be moved to, by store: moving between stores is allowed.
        stores = {"documents": DOCUMENT_FOLDERS, "money": MONEY_FOLDERS}
        return {"folders": list(listed), "counts": counts, "work": work, "receipt_categories": receipt_categories, "stores": stores, "jobs": jobs}

    def library_action(self, document_id, expected_hash, action, folder=None):
        if action == "move":
            validate_folder(folder)
        if action not in ("move", "trash", "restore"):
            raise ValueError("Unknown library action.")
        from .trash import cleanup, forget_donation_checks
        checks = set()
        with self.connection() as db:
            doc = db.execute("SELECT * FROM occurrences WHERE id=?", (document_id,)).fetchone()
            if doc is None:
                raise ValueError("Document not found in this library.")
            if doc["current_hash"] != expected_hash:
                raise RuntimeError("Document version changed. Refresh and confirm the action again.")
            if action == "move":
                if doc["deleted_at"]:
                    raise ValueError("Restore the document before moving it.")
            else:
                db.execute("UPDATE occurrences SET deleted_at=? WHERE id=?", (now() if action == "trash" else None, document_id))
                if action == "trash":  # Its donation checks and page images go with it; Restore doesn't bring them back.
                    checks = forget_donation_checks(db, document_id)
            if action != "move":
                db.execute("INSERT INTO library_events(document_id,blob_hash,action,detail,created_at) VALUES(?,?,?,?,?)", (document_id, expected_hash, action, folder or "", now()))
        if action == "move":
            self.library.ensure_document(document_id, expected_hash)
            self.library.organize(document_id, expected_hash, folder, "Manually filed by the user.", action="manual")
        elif checks:
            cleanup(self, only=checks)  # A failure stays queued for the next open or Empty trash.

    def organization_state(self, job, status, message, batch=None):
        with self.connection() as db:
            db.execute("UPDATE jobs SET organization_status=?,organization_message=?,organization_batch_id=? WHERE id=?", (status, message, batch, job))

    def versions(self, occurrence: int):
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT v.*,b.size FROM versions v JOIN blobs b ON b.hash=v.hash "
                                                  "WHERE occurrence_id=? ORDER BY v.id DESC", (occurrence,))]

    MODEL_RUN_FIELDS = ("model_id", "base_url", "started_at", "finished_at", "time_to_first_token_ms", "prompt_tokens",
                        "completion_tokens", "prompt_eval_ms", "generation_ms", "total_ms", "prompt_tokens_per_second",
                        "generation_tokens_per_second", "metrics_source", "input_bytes", "output_bytes", "finish_reason",
                        "status", "error_category")

    def record_model_run(self, task, owner_id, prompt_version, identity, metrics):
        with self.connection() as db:
            db.execute(f"INSERT INTO model_runs(task,owner_id,prompt_version,model_identity,{','.join(self.MODEL_RUN_FIELDS)}) "
                       f"VALUES(?,?,?,?,{','.join('?' * len(self.MODEL_RUN_FIELDS))})",
                       (task, owner_id, prompt_version, identity, *(metrics[key] for key in self.MODEL_RUN_FIELDS)))

    def remember_identity(self, fingerprint, config, metadata):
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO model_identities VALUES(?,?,?,?,?)",
                       (fingerprint, config.model, config.base_url, json.dumps(metadata, sort_keys=True), now()))

    def model_runs(self, owner_id=None, limit=50, task=None, status=None):
        clauses, params = [], []
        for column, value in (("r.owner_id", owner_id), ("r.task", task), ("r.status", status)):
            if value:
                clauses.append(f"{column}=?")
                params.append(value)
        query = ("SELECT r.*,i.metadata_json FROM model_runs r LEFT JOIN model_identities i ON i.fingerprint=r.model_identity"
                 + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY r.id DESC LIMIT ?")
        with self.connection() as db:
            return [dict(row) for row in db.execute(query, (*params, limit))]

    def model_run_facets(self):
        """The tasks and statuses present, for filters."""
        with self.connection() as db:
            return {"tasks": [row[0] for row in db.execute("SELECT DISTINCT task FROM model_runs ORDER BY 1")],
                    "statuses": [row[0] for row in db.execute("SELECT DISTINCT status FROM model_runs ORDER BY 1")]}

    def used_bytes(self) -> int:
        with self.connection() as db:
            return db.execute("SELECT coalesce(sum(size),0) FROM blobs").fetchone()[0]

    def document_version(self, occurrence: int, digest: str | None = None):
        with self.connection() as db:
            document = db.execute("SELECT * FROM occurrences WHERE id=?", (occurrence,)).fetchone()
            if document is None:
                raise ValueError("Document not found.")
            selected = digest or document["current_hash"]
            version = db.execute("SELECT * FROM versions WHERE occurrence_id=? AND hash=?", (occurrence, selected)).fetchone()
            if version is None:
                raise ValueError("This content version does not belong to the document.")
            return dict(document), dict(version)
