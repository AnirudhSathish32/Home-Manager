-- The revision belongs to the receipt, including when an edit is undone.
ALTER TABLE receipts ADD COLUMN tax_revision INTEGER NOT NULL DEFAULT 0 CHECK(tax_revision >= 0);
ALTER TABLE receipts ADD COLUMN tax_confirmed_revision INTEGER CHECK(tax_confirmed_revision IS NULL OR tax_confirmed_revision = tax_revision);

CREATE TRIGGER receipt_items_review_insert AFTER INSERT ON receipt_items
BEGIN
    UPDATE receipts SET tax_revision=tax_revision+1, tax_confirmed_revision=NULL
    WHERE id = NEW.receipt_id;
END;

CREATE TRIGGER receipt_items_review_delete AFTER DELETE ON receipt_items
BEGIN
    UPDATE receipts SET tax_revision=tax_revision+1, tax_confirmed_revision=NULL
    WHERE id = OLD.receipt_id;
END;

CREATE TRIGGER receipt_items_review_update AFTER UPDATE ON receipt_items
WHEN OLD.id IS NOT NEW.id
  OR OLD.receipt_id IS NOT NEW.receipt_id
  OR OLD.position IS NOT NEW.position
  OR OLD.added_key IS NOT NEW.added_key
  OR OLD.description IS NOT NEW.description
  OR OLD.line_total_minor IS NOT NEW.line_total_minor
  OR OLD.tax_code IS NOT NEW.tax_code
BEGIN
    UPDATE receipts SET tax_revision=tax_revision+1, tax_confirmed_revision=NULL
    WHERE id IN (OLD.receipt_id, NEW.receipt_id);
END;

CREATE TRIGGER receipt_tax_lines_review_insert AFTER INSERT ON receipt_tax_lines
BEGIN
    UPDATE receipts SET tax_revision=tax_revision+1, tax_confirmed_revision=NULL
    WHERE id = NEW.receipt_id;
END;

CREATE TRIGGER receipt_tax_lines_review_delete AFTER DELETE ON receipt_tax_lines
BEGIN
    UPDATE receipts SET tax_revision=tax_revision+1, tax_confirmed_revision=NULL
    WHERE id = OLD.receipt_id;
END;

CREATE TRIGGER receipt_tax_lines_review_update AFTER UPDATE ON receipt_tax_lines
WHEN OLD.id IS NOT NEW.id
  OR OLD.receipt_id IS NOT NEW.receipt_id
  OR OLD.position IS NOT NEW.position
  OR OLD.read_key IS NOT NEW.read_key
  OR OLD.added_key IS NOT NEW.added_key
  OR OLD.removed IS NOT NEW.removed
  OR OLD.code IS NOT NEW.code
  OR OLD.rate_text IS NOT NEW.rate_text
  OR OLD.taxable_minor IS NOT NEW.taxable_minor
  OR OLD.amount_minor IS NOT NEW.amount_minor
BEGIN
    UPDATE receipts SET tax_revision=tax_revision+1, tax_confirmed_revision=NULL
    WHERE id IN (OLD.receipt_id, NEW.receipt_id);
END;

PRAGMA user_version=88;
