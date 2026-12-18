"""Synthetic readings for receipt tax evidence."""

from test_receipt_tax_codes import item, receipt, tax_line


def s0():
    items = [item(f"{name} ITEM", amount, False, "groceries", code, f"line-{position}")
             for position, (name, amount, code) in enumerate(
                 [("A", 1000, "X"), ("B", 500, "X"), ("C", 382, "R"), ("D", 200, "N")], 3)]
    lines = [tax_line("TAX1", 116, 1500, "7.750", "line-8"), tax_line("TAX2", 14, 382, "3.750", "line-9")]
    return {**receipt(items, 130, 2212, 2082, tax_source="tax_lines", tax_lines=lines),
            "merchant": "SYNTH SUPER", "purchase_date": "2026-12-01"}
