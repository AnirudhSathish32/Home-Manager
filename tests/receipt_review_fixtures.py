"""Migration 088 metadata in tests of older schemas and financial readings."""

REVIEW_TRIGGERS = tuple(
    f"{table}_review_{event}"
    for table in ("receipt_items", "receipt_tax_lines")
    for event in ("insert", "delete", "update")
)


def rewind_receipt_review(db):
    """Remove 088 before dropping any of the columns its triggers reference."""
    for trigger in REVIEW_TRIGGERS:
        db.execute(f"DROP TRIGGER {trigger}")
    db.execute("ALTER TABLE receipts DROP COLUMN tax_confirmed_revision")
    db.execute("ALTER TABLE receipts DROP COLUMN tax_revision")


def check_unconfirmed_receipts(rows):
    """A new publication advances private review state even for identical financial rows."""
    for row in rows:
        assert row.pop("tax_revision") > 0
        assert row.pop("tax_confirmed_revision") is None
