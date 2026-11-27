"""Permanent document deletion, with shared evidence retained and durable file cleanup."""

from pathlib import PurePosixPath

from ..core.paths import safe_path
from .storage import digest_file

RECORDS = {"statements": "statement", "transactions": "transaction", "receipts": "receipt",
           "receipt_items": "receipt_item", "income_records": "income_record",
           "transaction_receipt_links": "receipt_link", "transaction_links": "transaction_link",
           "reconciliation_issues": "reconciliation_issue"}


def check_folder(parts):
    """The one `Donations` path cleanup may delete: a donation check's page images, `Donations/checks/<id>`. Exported zips are the person's files."""
    return len(parts) == 3 and parts[:2] == ("Donations", "checks") and parts[2].isascii() and parts[2].isdecimal()


def cleanup(store, only=None):
    """Only remove explicitly queued paths inside app-owned directories. Safe to retry. With `only` (a set of queued paths), just those:
    model work keeps running during a Trash action, so the rest of the queue waits for the next open or Empty trash."""
    with store.connection() as db:
        paths = db.execute("SELECT * FROM trash_cleanup").fetchall()
    if only is not None:
        paths = [row for row in paths if row["relative_path"] in only]
    failures = 0
    for row in paths:
        try:
            parts = PurePosixPath(row["relative_path"]).parts
            if len(parts) < 2 or parts[0] not in ("Library", "originals", "extracted", "Donations") or any(p in ("..", ".") for p in parts):
                raise ValueError("Invalid trash cleanup path.")
            if parts[0] == "Donations" and not check_folder(parts):
                raise ValueError("Invalid trash cleanup path.")
            target = safe_path(store.root.joinpath(*parts))
            target.relative_to(store.root)
            # A later scan may have captured the same bytes again after a failed
            # unlink. An old cleanup request must never delete newly referenced data.
            with store.connection() as db:
                if parts[0] == "Library":
                    live = db.execute("SELECT 1 FROM managed_files WHERE relative_path=?", ("/".join(parts[1:]),)).fetchone()
                elif parts[0] == "originals":
                    live = db.execute("SELECT 1 FROM blobs WHERE hash=?", (target.stem,)).fetchone()
                elif parts[0] == "Donations":  # An id a new check has taken since is never touched.
                    live = db.execute("SELECT 1 FROM donation_checks WHERE id=?", (int(parts[2]),)).fetchone()
                else:
                    live = db.execute("SELECT 1 FROM parse_runs WHERE id=?", (parts[1],)).fetchone()
                if live:
                    db.execute("DELETE FROM trash_cleanup WHERE relative_path=?", (row["relative_path"],))
                    continue
            if row["is_directory"] and target.exists():
                # Validate every descendant before deleting any; do not follow reparse points.
                children = [safe_path(child) for child in target.rglob("*")]
                for child in sorted(children, key=lambda p: len(p.parts), reverse=True):
                    child.relative_to(target)
                    child.rmdir() if child.is_dir() else child.unlink(missing_ok=True)
                target.rmdir()
            elif not row["is_directory"]:
                target.unlink(missing_ok=True)
            with store.connection() as db:
                db.execute("DELETE FROM trash_cleanup WHERE relative_path=?", (row["relative_path"],))
        except (OSError, ValueError):
            failures += 1
    return failures


def forget_donation_checks(db, document_id):
    """Delete the donation checks, built or by hand, of a document moved to Trash and of the later pages grouped under it, and queue their page
    folders. Returns the queued paths. Runs in the caller's transaction; the caller then runs `cleanup(store, only=paths)` (docs/documents.md "Trash")."""
    ids = [row[0] for row in db.execute(
        "SELECT c.id FROM donation_checks c WHERE c.document_id=? OR c.document_id IN (SELECT p.occurrence_id FROM document_group_pages p "
        "JOIN document_groups g ON g.id=p.group_id AND g.status='confirmed' JOIN document_group_pages l ON l.group_id=g.id AND l.page_no=1 "
        "WHERE p.page_no>1 AND l.occurrence_id=?)", (document_id, document_id))]
    paths = [f"Donations/checks/{check}" for check in ids]
    db.executemany("INSERT OR IGNORE INTO trash_cleanup VALUES(?,1)", [(path,) for path in paths])
    db.executemany("DELETE FROM donation_checks WHERE id=?", [(check,) for check in ids])
    return set(paths)


def queue_orphaned_checks(store):
    """At open, queue every `Donations/checks/<id>` folder no check row has: left by account deletion, by a stop between deleting a row and its folder,
    or by a Donate whose document went to Trash. Only at open, so no check can be half-made at the time."""
    folder = store.root / "Donations" / "checks"
    if not folder.is_dir():
        return
    named = {path.name for path in folder.iterdir() if path.is_dir() and not path.is_symlink() and path.name.isascii() and path.name.isdecimal()}
    if not named:
        return
    with store.connection() as db:
        live = {str(row[0]) for row in db.execute("SELECT id FROM donation_checks")}
        db.executemany("INSERT OR IGNORE INTO trash_cleanup VALUES(?,1)", [(f"Donations/checks/{name}",) for name in named - live])


def empty(store, scope=None):
    """Caller holds the manager mutex with background work idle and the library lock. With a scope (money or documents),
    only that section's Trash: the trashed documents in its folders, with the later pages grouped under them."""
    if cleanup(store):
        raise ValueError("Previous trash cleanup could not finish. Close files open in other programs and try again.")
    scoped, scope_params = store.scope_clause(scope)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        ids = {row[0] for row in db.execute(store.library_query() + "SELECT id FROM library WHERE deleted_at IS NOT NULL AND "
                                            f"coalesce(grouped_under,id) IN (SELECT id FROM library WHERE grouped_under IS NULL{scoped})",
                                            scope_params)}
        if not ids:
            return {"deleted": 0, "cleanup_pending": 0}
        # Ordinary tables only: the full-text index (a virtual table and its shadow tables) follows document_passages by trigger.
        tables = [row[0] for row in db.execute("SELECT name FROM pragma_table_list WHERE schema='main' AND type='table' AND name NOT LIKE 'sqlite_%'")]
        rows = {table: {row["_rowid"]: dict(row) for row in db.execute(f'SELECT rowid AS _rowid,* FROM "{table}"')} for table in tables}
        doomed = {table: set() for table in tables}
        doomed["occurrences"] = ids
        hashes = {row["hash"] for row in rows["versions"].values() if row["occurrence_id"] in ids}
        retained = {row["hash"] for row in rows["versions"].values() if row["occurrence_id"] not in ids}
        doomed["blobs"] = {key for key, row in rows["blobs"].items() if row["hash"] in hashes - retained}

        # Canonical records can be shared by duplicate documents/imports. Transfer their
        # ownership to surviving evidence before following foreign-key dependencies.
        for table in ("statements", "transactions", "receipts", "income_records"):
            column = "source_document_id" if table == "transactions" else "document_id"
            for key, row in rows[table].items():
                if row[column] not in ids:
                    continue
                candidates = [link["document_id"] for link in rows["financial_evidence_links"].values()
                              if link["record_type"] == RECORDS[table] and link["record_id"] == row["id"] and link["document_id"] not in ids]
                if table != "transactions":
                    candidates += [v["occurrence_id"] for v in rows["versions"].values()
                                   if v["hash"] == row["blob_hash"] and v["occurrence_id"] not in ids]
                else:
                    evidence_hashes = {link["blob_hash"] for link in rows["financial_evidence_links"].values()
                                       if link["record_type"] == "transaction" and link["record_id"] == row["id"]}
                    candidates += [v["occurrence_id"] for v in rows["versions"].values()
                                   if v["hash"] in evidence_hashes and v["occurrence_id"] not in ids]
                if candidates:
                    row[column] = min(candidates)
                    db.execute(f'UPDATE "{table}" SET "{column}"=? WHERE rowid=?', (row[column], key))

        for table in ("financial_evidence_links", "extraction_runs"):
            for key, row in rows[table].items():
                if row["document_id"] not in ids:
                    continue
                digest = row.get("blob_hash")
                if table == "extraction_runs":
                    digest = next(p["blob_hash"] for p in rows["parse_runs"].values() if p["id"] == row["parse_run_id"])
                candidates = [v["occurrence_id"] for v in rows["versions"].values() if v["hash"] == digest and v["occurrence_id"] not in ids]
                if candidates:
                    row["document_id"] = min(candidates)
                    db.execute(f'UPDATE "{table}" SET document_id=? WHERE rowid=?', (row["document_id"], key))

        # A statement groups transactions, but is not necessarily their only source.
        # Ownership and duplicate evidence have already been transferred above.
        independent_transactions = {
            key for key, row in rows["transactions"].items()
            if row["source_document_id"] is not None and row["source_document_id"] not in ids
            or any(link["record_type"] == "transaction" and link["record_id"] == row["id"]
                   and link["document_id"] not in ids for link in rows["financial_evidence_links"].values())
        }
        foreign = {table: list(db.execute(f'PRAGMA foreign_key_list("{table}")')) for table in tables}
        changed = True
        while changed:
            changed = False
            for table in tables:
                for fk in foreign[table]:
                    # A recurring bill outlives the receipt or document it was proposed from; only the link is cleared below.
                    if table == "recurring_obligations" and fk["from"] in ("source_receipt_id", "source_document_id"):
                        continue
                    targets = {rows[fk["table"]][key][fk["to"]] for key in doomed[fk["table"]]}
                    additions = {key for key, row in rows[table].items() if row[fk["from"]] in targets} - doomed[table]
                    if table == "transactions" and fk["from"] == "statement_id":
                        additions -= independent_transactions
                    if additions:
                        doomed[table].update(additions)
                        changed = True
            # These provenance and family tables use typed IDs rather than SQL foreign keys. Ids are reused once
            # deleted, so a row left behind here would attach itself to the next record that gets the same id.
            for table, kind in RECORDS.items():
                targets = {rows[table][key]["id"] for key in doomed[table]}
                for dependent in ("financial_evidence_links", "review_events", "record_corrections", "reconciliation_issues",
                                  "record_shares", "family_assignments"):
                    if dependent == "record_corrections" and kind == "receipt_item":
                        continue  # Item price corrections are keyed by receipt, not the replaceable item id.
                    additions = {key for key, row in rows[dependent].items()
                                 if (row["record_type"] == kind or dependent == "record_corrections" and kind == "receipt" and row["record_type"] == "receipt_item")
                                 and row["record_id"] in targets} - doomed[dependent]
                    if additions:
                        doomed[dependent].update(additions)
                        changed = True

        removed_statements = {rows["statements"][key]["id"] for key in doomed["statements"]}
        for key, row in rows["transactions"].items():
            if key not in doomed["transactions"] and row["statement_id"] in removed_statements:
                db.execute("UPDATE transactions SET statement_id=NULL WHERE rowid=?", (key,))

        removed_receipts = {rows["receipts"][key]["id"] for key in doomed["receipts"]}
        for row in rows["recurring_obligations"].values():
            receipt = None if row["source_receipt_id"] in removed_receipts else row["source_receipt_id"]
            document = None if row["source_document_id"] in ids else row["source_document_id"]
            if (receipt, document) != (row["source_receipt_id"], row["source_document_id"]):
                db.execute("UPDATE recurring_obligations SET source_receipt_id=?,source_document_id=? WHERE id=?", (receipt, document, row["id"]))
        owners = {rows[table][key]["id"] for table in ("parse_runs", "reasoning_runs", "extraction_runs", "organization_runs") for key in doomed[table]}
        doomed["model_runs"] = {key for key, row in rows["model_runs"].items() if row["owner_id"] in owners}

        paths = []
        for key in doomed["managed_files"]:
            row = rows["managed_files"][key]
            path = store.library.path(row["relative_path"])
            if path.exists() and digest_file(path) != row["blob_hash"]:
                raise ValueError("A managed file was edited after capture. Preserve the edit before emptying Trash.")
            paths.append((path.relative_to(store.root).as_posix(), 0))
        for key in doomed["blobs"]:
            paths.append((store.blob_path(rows["blobs"][key]["hash"]).relative_to(store.root).as_posix(), 0))
        for key in doomed["parse_runs"]:
            paths.append((f'extracted/{rows["parse_runs"][key]["id"]}', 1))
        for key in doomed["donation_checks"]:
            paths.append((f'Donations/checks/{rows["donation_checks"][key]["id"]}', 1))
        db.executemany("INSERT OR IGNORE INTO trash_cleanup VALUES(?,?)", paths)
        # All dependencies are included; defer checks until the complete graph is removed.
        db.execute("PRAGMA defer_foreign_keys=ON")
        for table, keys in doomed.items():
            db.executemany(f'DELETE FROM "{table}" WHERE rowid=?', [(key,) for key in keys])
    return {"deleted": len(ids), "cleanup_pending": cleanup(store)}
