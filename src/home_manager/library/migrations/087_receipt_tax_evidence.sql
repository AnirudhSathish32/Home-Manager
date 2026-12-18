-- Keep the reading's tax evidence separate from later corrections.
ALTER TABLE receipts ADD COLUMN tax_legend_json TEXT;
ALTER TABLE receipts ADD COLUMN read_tax_source TEXT;
ALTER TABLE receipt_items ADD COLUMN read_taxed INTEGER;
ALTER TABLE receipt_tax_lines ADD COLUMN read_key TEXT;
ALTER TABLE receipt_tax_lines ADD COLUMN read_json TEXT;
ALTER TABLE receipt_tax_lines ADD COLUMN added_key TEXT;
ALTER TABLE receipt_tax_lines ADD COLUMN covers_json TEXT;
ALTER TABLE receipt_tax_lines ADD COLUMN removed INTEGER NOT NULL DEFAULT 0 CHECK (removed IN (0,1));

UPDATE receipts SET read_tax_source=tax_source WHERE tax_source IS NOT NULL;
UPDATE receipt_items SET read_taxed=taxed WHERE taxed IS NOT NULL AND added_key IS NULL;
WITH numbered AS (
    SELECT id, row_number() OVER (PARTITION BY receipt_id, code ORDER BY position) AS ordinal
    FROM receipt_tax_lines
)
UPDATE receipt_tax_lines
SET read_key=lower(hex(code || '#' || numbered.ordinal)),
    read_json=json_object('code',code,'rate_text',rate_text,'taxable_minor',taxable_minor,'amount_minor',amount_minor)
FROM numbered WHERE numbered.id=receipt_tax_lines.id;

PRAGMA user_version=87;
