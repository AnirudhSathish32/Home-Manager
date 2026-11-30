-- A computer screenshot as a donation source (docs/evals.md "Donating from the document page"). Rebuilt like 082: its table with
-- 'screenshot' added to the source_kind CHECK. Every row and column is kept as it was; no check's source changes. Both foreign keys,
-- the UNIQUE key, AUTOINCREMENT (so a freed id is never reused) and the index stay.
CREATE TABLE "donation_checks_new" (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES occurrences(id),
    blob_hash TEXT NOT NULL REFERENCES blobs(hash),
    record_type TEXT NOT NULL CHECK (record_type IN ('receipt','statement','income_record')),
    record_id INTEGER NOT NULL,
    document_type TEXT NOT NULL CHECK (document_type IN ('receipt','bill','bank_statement','credit_card_statement','paystub')),
    extraction_run_id TEXT NOT NULL,
    extraction_version TEXT NOT NULL,
    proposal_json TEXT NOT NULL,
    answers_json TEXT NOT NULL,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('phone_photo','scan','screenshot','native_pdf','image_pdf')),
    -- Boxes to black out before export, as fractions of each page: [{"page": 1, "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.05}].
    redactions_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL CHECK (status IN ('draft','checked')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    -- NULL: checked by hand on the Donate page. 'review': built from a record accepted into the ledger. 'corrections': built from your
    -- hand corrections of a record waiting for review.
    built_from TEXT CHECK (built_from IS NULL OR built_from IN ('review','corrections')),
    -- The donation file (donation-<12 hex>.zip) this check last went into, and when.
    exported_in TEXT,
    exported_at TEXT,
    -- When the person first opened the check's view.
    opened_at TEXT,
    UNIQUE (record_type, record_id, blob_hash)
) STRICT;
INSERT INTO "donation_checks_new"("id","document_id","blob_hash","record_type","record_id","document_type","extraction_run_id","extraction_version","proposal_json","answers_json","source_kind","redactions_json","status","created_at","updated_at","built_from","exported_in","exported_at","opened_at")
SELECT "id","document_id","blob_hash","record_type","record_id","document_type","extraction_run_id","extraction_version","proposal_json","answers_json","source_kind","redactions_json","status","created_at","updated_at","built_from","exported_in","exported_at","opened_at" FROM "donation_checks";
-- Carry AUTOINCREMENT's counter over, so an id freed by Trash above the highest kept row is still never given again.
DELETE FROM sqlite_sequence WHERE name='donation_checks_new';
INSERT INTO sqlite_sequence(name,seq) SELECT 'donation_checks_new',seq FROM sqlite_sequence WHERE name='donation_checks';
DROP TABLE "donation_checks";
ALTER TABLE "donation_checks_new" RENAME TO "donation_checks";
CREATE INDEX donation_checks_document ON donation_checks(document_id);

PRAGMA user_version=84;
