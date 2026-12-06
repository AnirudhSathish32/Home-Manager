"""The shadow engine: the table engines on a photo page with boxes, for the evals only (docs/documents.md "Reading documents").

The app reads a photo with no positions and records its engine stage as not run (docs/documents.md "Reading documents"), so nothing in `src/home_manager` calls this
module; the eval suite does, on a shared page a `spans` reading gave (tests/test_reading_stages_static.py "shadow"). It returns the engines' rows and saves, records and
sends nothing: no amount from a photo is ever kept.
"""

from . import item_tables, table_engine
from .shared_page import SharedPage


def shadow_engine_rows(page: SharedPage) -> dict[str, list]:
    """The rows the two table engines find on one shared page: {"table_engine": [EngineRow], "item_tables": [ItemRow]}. A page with no boxes raises ValueError."""
    if not isinstance(page, SharedPage) or page.coordinate_system is None:
        raise ValueError("The shadow engine reads a page with boxes.")
    return {"table_engine": [row for table in table_engine.read_pages([page]).tables for row in table.rows],
            "item_tables": [row for table in item_tables.read_pages([page]).tables for row in table.rows]}
