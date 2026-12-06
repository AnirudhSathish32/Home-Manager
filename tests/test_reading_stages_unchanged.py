"""Nothing changes for documents read today (specs/reading-stages: SC-14, CK-API).

The expected values are the committed characterization of the code before the feature (tests/reading_stages_data, never regenerated); this file reads the same
things from the code as it is and compares. This slice's part: the handoff, viewer and search items of SC-14.1 (`-k handoff`) and the API's (`-k api`). The
engines' and finance layers' items belong to the slice that moves them, and the photo and PDF readings of the later slices add theirs here.
"""

import contextlib
import json
from pathlib import Path
import tempfile

import pytest

from home_manager.documents.pdf_reader import read_result
import reading_stages_fixtures as rsf

DATA = Path(__file__).resolve().parent / "reading_stages_data"
SAMPLE = 10  # every tenth case of each generator, and its first: the cases of one generator differ in layout, not in kind
REACHED = {"statement": 200, "bill": 120, "paystub": 120, "receipt": 120, "investment": 120}


def generator_cases(kind):
    return list(range(0, REACHED[kind], SAMPLE))


@pytest.mark.parametrize("kind", rsf.PIN_GENERATORS)
def test_handoff_items_of_every_sampled_generator_case_equal_the_characterization(kind):
    """SC-14.1: `native_page`, `project_page`, `evidence_*`, `context_tables`, `citation_lines`, `viewer_context` and `saved_lines` of a text PDF read now equal CH-1's."""
    base = rsf.baseline()
    cases = base.read_gzip(DATA / "ch1" / f"{kind}.json.gz")["cases"]
    wrong = {}
    for index in generator_cases(kind):
        with tempfile.TemporaryDirectory(prefix="hm-handoff-") as temporary:
            result, payload = base.read_only(temporary, base.GENERATORS[kind].layout(index).pages)
        differences = rsf.handoff_differences(result, payload, cases[f"case{index}"]["read"])
        if differences:
            wrong[index] = differences
    assert wrong == {}


SPECIAL = {"TP-U-OVL": ("write_tp_u_ovl", None, None), "TP-U-UNI": ("write_tp1", (("unicode_mapping",), {}), None), "TP-U-DEG": ("write_tp1", (("degenerate_glyph",), {}), None),
           "TP-V": ("write_tp_v", None, None), "MX-1": ("write_mx1", None, "mx1")}


@pytest.mark.parametrize("name", sorted(SPECIAL))
def test_handoff_items_of_the_untrusted_the_model_table_and_the_mixed_pdfs_equal_the_characterization(local_model, name):
    """TP-U ×3 (an untrusted layout), TP-V (a layout with no table beside model tables) and MX-1 (a text page and a scanned one): `native_page` stays false where it was."""
    base = rsf.baseline()
    writer, injection, raw = SPECIAL[name]
    expected = base.read_gzip(DATA / "ch1" / "special.json.gz")["cases"][name]["read"]

    def read_now(injection):
        with base.library() as (store, root):
            source = root / f"{name.lower()}.pdf"
            getattr(rsf, writer)(source)
            doc = base.add_document(store, source.name, source)
            with (rsf.injected_issue(*injection[0], **injection[1]) if injection else contextlib.nullcontext()):
                run_id, service = base.read(store, local_model, doc, raw=[rsf.mx1_reply()] if raw else None)
            assert service.get(run_id)["status"] == "succeeded"
            return base.stored_result(service, run_id)

    result, payload = read_now(injection)
    if name == "TP-V" and (result.pages[0].layout.tables or not result.pages[0].vision_tables):
        result, payload = read_now((("pdf_table_ambiguous",), {"plain_tables": True}))  # the plan's alternative: a layout that finds a table has it emptied
    assert rsf.handoff_differences(result, payload, expected) == []
    if name != "MX-1":
        assert rsf.handoff_pages(result)[0]["native_page"] is False


def test_handoff_items_of_the_synthetic_eval_pdfs_equal_the_characterization():
    base = rsf.baseline()
    expected = base.read_gzip(DATA / "ch1" / "evals_synthetic.json.gz")["cases"]["cases"]
    with tempfile.TemporaryDirectory(prefix="hm-handoff-") as temporary:
        root = Path(temporary)
        cases = base.synthetic_pdf_cases(root / "corpus")
        assert {name for name, _, _ in cases} == set(expected)
        for name, path, _ in cases:
            folder = root / name
            folder.mkdir()
            result, payload = base.read_only(folder, source=path)
            assert rsf.handoff_differences(result, payload, expected[name]) == [], name


# --- The API (CK-API.1, .2) ---------------------------------------------------------------------------------------------------------------------------

def test_api_ck_api_1_and_2_the_responses_equal_the_characterization_and_show_no_stages(local_model):
    """`GET /api/receipt-runs/{id}` for a reading of each kind, the history of each document, Settings and an unknown run: byte-equal to CH-5 (stripped); no key
    names a stage or a raw reply."""
    base = rsf.baseline()
    expected = json.loads((DATA / "ch5.json").read_text(encoding="utf-8"))
    found = base.plain(base.ch5(local_model))
    assert found["runs"].keys() == expected["runs"].keys()
    for kind in expected["runs"]:
        assert found["runs"][kind] == expected["runs"][kind], kind
        assert found["history"][kind] == expected["history"][kind], kind
    assert found["settings"] == expected["settings"] and found["unknown_run"] == expected["unknown_run"]

    def keys(value):
        if isinstance(value, dict):
            return {str(key) for key in value} | {name for item in value.values() for name in keys(item)}
        return {name for item in value for name in keys(item)} if isinstance(value, list) else set()

    names = set().union(*(keys(item["body"]) for kind in found["runs"] for item in (found["runs"][kind], found["history"][kind]) if item["status"] == 200))
    assert not [name for name in names if "stage" in name.lower() or "raw_reply" in name.lower() or "raw-reply" in name.lower()]


def test_api_the_view_of_every_loadable_saved_reading_is_what_get_returns(local_model):
    """`view` (the API's read) is `get` for every reading that converts (FR-15: the response is unchanged)."""
    base = rsf.baseline()
    bases = {source: base.real_reading(local_model, source) for source in ("tp1", "mx1")}
    for name, saved in rsf.saved_readings(lambda source: bases[source]).items():
        with base.library() as (store, root):
            file_name, writer = base.SOURCES[saved["source"]]
            writer(root / file_name)
            doc = base.add_document(store, file_name, root / file_name)
            rsf.bind_hash(saved, doc["current_hash"])
            run_id = rsf.install(store, doc, saved)
            service = base.ReceiptService(store)
            assert json.dumps(service.view(run_id), sort_keys=True) == json.dumps(service.get(run_id), sort_keys=True), name
            assert read_result(saved["result"]) is not None
