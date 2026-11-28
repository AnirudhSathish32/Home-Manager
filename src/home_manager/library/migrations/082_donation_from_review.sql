-- Donating from the document page (docs/evals.md "Donating from the document page"): a donation check can be built from the
-- review, a bill can be checked, and the check remembers which donation file it went into and whether the person opened it.
-- Rebuilt like 059: 057's table with 'bill' added to the type CHECK and four nullable columns. Every row is kept. built_from,
-- exported_in and exported_at stay NULL (made by hand, in no file yet); opened_at is created_at, because every earlier check was
-- made on the Donate page, whose Check opens its view at once. Both foreign keys stay as in 057. The id is AUTOINCREMENT, so an id freed
-- by Trash is never given to another check: a page worker still running for a deleted check can then never meet someone else's row or folder.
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
    source_kind TEXT NOT NULL CHECK (source_kind IN ('phone_photo','scan','native_pdf','image_pdf')),
    -- Boxes to black out before export, as fractions of each page: [{"page": 1, "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.05}].
    redactions_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL CHECK (status IN ('draft','checked')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    -- NULL: checked by hand on the Donate page. 'review': built from a record you confirmed. 'corrections': built from your hand
    -- corrections of a record you hadn't confirmed.
    built_from TEXT CHECK (built_from IS NULL OR built_from IN ('review','corrections')),
    -- The donation file (donation-<12 hex>.zip) this check last went into, and when.
    exported_in TEXT,
    exported_at TEXT,
    -- When the person first opened the check's view.
    opened_at TEXT,
    UNIQUE (record_type, record_id, blob_hash)
) STRICT;
INSERT INTO "donation_checks_new"("id","document_id","blob_hash","record_type","record_id","document_type","extraction_run_id","extraction_version","proposal_json","answers_json","source_kind","redactions_json","status","created_at","updated_at","built_from","exported_in","exported_at","opened_at")
SELECT "id","document_id","blob_hash","record_type","record_id","document_type","extraction_run_id","extraction_version","proposal_json","answers_json","source_kind","redactions_json","status","created_at","updated_at",NULL,NULL,NULL,"created_at" FROM "donation_checks";
DROP TABLE "donation_checks";
ALTER TABLE "donation_checks_new" RENAME TO "donation_checks";
CREATE INDEX donation_checks_document ON donation_checks(document_id);

PRAGMA user_version=82;
