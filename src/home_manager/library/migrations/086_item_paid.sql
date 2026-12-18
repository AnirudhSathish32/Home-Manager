-- receipt_items.paid_minor: an item's Paid as you set it in its row's Correct or in Add a line (docs/money.md "Item categories and splits"),
-- as a magnitude: the line's sign (a returned item's is negative) signs it when the receipt is shared out. NULL: worked out, as before.
-- NULL on every existing row, so nothing already stored changes.
ALTER TABLE receipt_items ADD COLUMN paid_minor INTEGER CHECK (paid_minor IS NULL OR paid_minor >= 0);

PRAGMA user_version=86;
