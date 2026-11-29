-- Lines a person adds to a recorded receipt, bill or pay stub (docs/money.md "Corrections"; specs/add-missed-line).
-- Three columns and two indexes; no row is touched, so every line already stored keeps added_key NULL and every record total_from_lines 0.
ALTER TABLE receipt_items ADD COLUMN added_key TEXT CHECK (added_key IS NULL OR (length(added_key) = 32 AND added_key NOT GLOB '*[^0-9a-f]*'));
ALTER TABLE income_lines ADD COLUMN added_key TEXT CHECK (added_key IS NULL OR (length(added_key) = 32 AND added_key NOT GLOB '*[^0-9a-f]*'));
-- total_from_lines: 1 when the bill's latest reading counted its lines' sum because it read no new charges (docs/money.md "Bills and their lines").
ALTER TABLE receipts ADD COLUMN total_from_lines INTEGER NOT NULL DEFAULT 0 CHECK (total_from_lines IN (0, 1));
CREATE UNIQUE INDEX receipt_items_added ON receipt_items(receipt_id, added_key) WHERE added_key IS NOT NULL;
CREATE UNIQUE INDEX income_lines_added ON income_lines(income_record_id, added_key) WHERE added_key IS NOT NULL;
PRAGMA user_version=83;
