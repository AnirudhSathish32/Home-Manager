"""Receipt tax evidence in real capture and replay, using only synthetic originals."""
from copy import deepcopy
import json
import zipfile

import pytest

from document_forms_fixtures import record_document
from evals import intake, replay, report, run
from evals.corpus import Corpus
from evals.stages import measures as metrics
from evals.stages import report as stages
from model_server import vision_answer
import stage_replay_fixtures as fx
from test_receipts import make_receipt
from test_stage_replay_replay import candidates_of, results_of, run_replay, summary_of
from test_tax_answer_format import IDS, V3, bundle, receipt
from test_tax_donation_review import CHOICE, app, confirm, export_one, seed_tax, undo  # noqa: F401
from test_tax_grading import candidate, evaluate

LINES = ["SYNTH SUPER", "2026-12-01", "A ITEM 10.00 X", "B ITEM 5.00 X", "C ITEM 3.82 R", "D ITEM 2.00 N",
         "SUBTOTAL 20.82", "TAX1 7.750 % 15.00 1.16", "TAX2 3.750 % 3.82 0.14", "TAX 1.30", "TOTAL 22.12"]


def test_sc31_clear_and_undo(app):
    api, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    manager.ledger.review("receipt", rid, "needs_review")
    service = manager.donations()
    path = f"/api/receipts/{rid}/items/3"
    cleared = api.patch(path, json={"tax_code": ""}).json()
    cid = service.donate("receipt", rid)["id"]
    first, data = export_one(service, cid)
    assert service.get(cid)["tax"] == data["tax"]
    original = first.read_bytes()
    record = candidate()
    record["items"][2].pop("tax_code")
    for right in (1, 0):
        grades, tax = evaluate(data, record)
        assert not grades["rows"]["scored"]
        assert tax["marks"] == {"right": right, "checked": 1}
        if right:
            record["items"].pop(2)
    undo(api, rid, cleared["correction_ids"]).raise_for_status()
    with pytest.raises(ValueError, match="Nothing"):
        service.export([cid])
    assert list(first.parent.iterdir()) == [first] and first.read_bytes() == original
    api.patch(path, json={"tax_code": "Z"}).raise_for_status()
    assert export_one(service, cid)[1]["tax"]["marks"] == [{"row": 2, "value": "Z", "state": "fixed"}]


def capture(corpus, replies, n):
    with fx.recording_model() as server:
        server["by_schema"] = {key: values * n for key, values in replies.items()}
        server["by_schema"]["document_transcription"] = [vision_answer(LINES)] * n
        return run.run(corpus, fx.config_for(server), split="all", capture_stages=True, network_guard=False, echo=lambda _: None)


def test_sc35_sc37_export_capture_replay(app, tmp_path, monkeypatch):
    api, manager, model = app
    seeded = seed_tax(manager, model)
    service = manager.donations()
    corpus = Corpus.create(tmp_path / "corpus")
    for i in range(3):
        rid = seeded["rid"]
        if i:
            _, _, extraction = record_document(manager, model, f"private-path-{i}.png",
                                               [*LINES, f"PRIVATE-REPLY-{i}"], deepcopy(seeded["replies"]))
            rid = extraction["publication"]["id"]
        confirm(manager, "receipt", rid)
        service.tax_review(rid, service.tax_review(rid)["version"])
        api.put(f"/api/receipts/{rid}/tax-coverage", json=CHOICE).raise_for_status()
        cid = service.donate("receipt", rid)["id"]
        archive, _ = export_one(service, cid)
        case_id, = intake.add(corpus, archive, donor=f"private-{i}")
        intake.admit(corpus, case_id)
    baseline = capture(corpus, seeded["replies"], 3)
    missing = dict(checked=3, predicted=0, missing=3, right=0)
    partial = dict(checked=3, predicted=2, missing=1, right=1)
    assert len(results_of(baseline)) == 3
    assert summary_of(baseline)["candidates"]["synthetic"]["receipt_tax"]["coverage"] == {"suppressed": True}
    for line in results_of(baseline):
        assert line["status"] == "ok"
        assert line["details"]["receipt_tax"]["coverage"] == missing
    assert "| Coverage accuracy | unavailable |" in (baseline / "report.md").read_text()
    original = replay.run_case

    def future_reader(case, config, *args, **kwargs):
        status, record, details, version = original(case, config, *args, **kwargs)
        if config["reasoning"] == "test-reasoning":
            record["tax_coverage"] = {"X": [0], "R": [0]}
        return status, record, details, version

    monkeypatch.setattr(replay, "run_case", future_reader)
    with fx.recording_model() as server:
        server["by_schema"] = {key: values * 6 for key, values in seeded["replies"].items()}
        folder = run_replay(corpus, baseline, "reasoning", private=True, config=candidates_of(server))
    lines = results_of(folder)
    assert len(lines) == 6
    for line in lines:
        assert line["details"]["receipt_tax"]["coverage"] == (missing if line["candidate"].endswith("one") else partial)
        assert line["grades"] == results_of(baseline)[0]["grades"]
    measures = stages.read_measures(folder)
    assert len(measures) == 6
    for line in measures:
        final = line["measures"]["final", None]
        one = line["candidate"].endswith("one")
        assert final["tax_coverage_missing"] == {"n": 3 if one else 1, "of": 3}
        assert final.get("tax_coverage_accuracy") == (None if one else {"n": 1, "of": 2})
        assert final["tax_marks"] == {"n": 4, "of": 4}
        assert not any("right" in label for _, rows in stages.differences(line["measures"]) for label, *_ in rows)
    control = run_replay(corpus, baseline, "parser", private=True)
    for filename in ("results.jsonl", "stage-measures.jsonl", "summary.json", "report.md"):
        text = (control / filename).read_text()
        assert "receipt_tax" not in text and "tax_coverage" not in text and "Coverage accuracy" not in text

    for n in (3, 2, 1):
        if n < 3:
            intake.withdraw(corpus, f"private-{n}")
        report.rebuild(corpus, folder)
        text = (folder / "report.md").read_text()
        assert f"| Coverage checked | {3*n} | {3*n} |" in text
        assert f"| Coverage predicted | 0 | {2*n} |" in text
        assert f"| Coverage right | 0 | {n} |" in text
        assert f"| Coverage missing | {3*n} | {n} |" in text
        assert f"| Coverage accuracy | unavailable | {n}/{2*n} |" in text
        assert f"| Tax coverage accuracy | unavailable | {n} of {2*n} |" in text
        assert "better" not in text and "worse" not in text
        for saved in (baseline, folder):
            data = report.check_summary(summary_of(saved))
            if saved == folder:
                assert {c["reasoning"] for c in data["candidates"].values()} == {"synthetic-reasoning", "test-reasoning"}
            for entry in data["candidates"].values():
                tax = entry["receipt_tax"]
                expected = {"suppressed": True}
                if n == 3 and entry["reasoning"] == "test-reasoning":
                    expected = dict(checked=9, predicted=6, missing=3, right=3)
                    for change in ({"unknown": 3}, {"right": "secret"}, {"right": True}, {"right": 3.0},
                                   {"right": 2}, {"right": 7}, {"checked": 8}, {"suppressed": True}, {"cases": 3}):
                        modified = deepcopy(data)
                        target = next(c for c in modified["candidates"].values() if c["reasoning"] == "test-reasoning")
                        target["receipt_tax"]["coverage"].update(change)
                        with pytest.raises(ValueError, match="receipt_tax"):
                            report.check_summary(modified)
                assert tax["coverage"] == expected
                assert "tax_" not in json.dumps([entry.get("scorecard"), entry.get("ab")])
            assert all(value not in json.dumps(data) for value in ("TAX1", "TAX2", "SYNTH SUPER", "private-", "PRIVATE-REPLY", str(tmp_path)))


def test_sc36_mixed_replay_and_legacy_rebuild(app, tmp_path):
    _, manager, model = app
    replies = seed_tax(manager, model)["replies"]
    corpus = Corpus.create(tmp_path / "mixed")
    source, archive = tmp_path / "wire.zip", tmp_path / "cases.zip"
    bundle(source, receipt(V3))
    image = tmp_path / "receipt.png"
    make_receipt(image, LINES)
    # The format fixture has signature-only originals. Supply full photos for extraction.
    with zipfile.ZipFile(source) as wire, zipfile.ZipFile(archive, "w") as out:
        for name in wire.namelist():
            out.writestr(name, image.read_bytes() if name.endswith(".png") else wire.read(name))
    before = archive.read_bytes()
    assert intake.add(corpus, archive) == IDS
    for case_id in IDS:
        intake.admit(corpus, case_id)
    baseline = capture(corpus, replies, 3)
    with fx.recording_model() as server:
        server["by_schema"] = {key: values * 3 for key, values in replies.items()}
        config = candidates_of(server, (("current", "synthetic-reasoning"),))
        folder = run_replay(corpus, baseline, "reasoning", private=True, config=config)
    for saved in (baseline, folder):
        lines = {line["case_id"]: line for line in results_of(saved)}
        assert set(lines) == set(IDS)
        assert all(line["status"] == "ok" for line in lines.values())
        assert not lines[IDS[0]]["grades"]["fields"]["receipt_kind"]["checked"]
        assert [key for key, line in lines.items() if "receipt_tax" in line["details"]] == IDS[2:]
        assert "| Coverage checked | 3 |" in (saved / "report.md").read_text()
    assert archive.read_bytes() == before

    # Rebuild the same report from just the two legacy rows and their corresponding stage measures.
    for filename in ("results.jsonl", "stage-measures.jsonl"):
        path = folder / filename
        path.write_text("".join(row for row in path.read_text().splitlines(True) if json.loads(row)["case_id"] != IDS[2]))
    report.rebuild(corpus, folder)
    assert "receipt_tax" not in json.dumps(summary_of(folder))
    assert "Coverage" not in (folder / "report.md").read_text()


@pytest.mark.parametrize("checked,accuracy", [(True, "3/3"), (False, "not checked")])
def test_sc35_sc39_complete_or_unchecked_and_empty_lists(checked, accuracy):
    data = receipt(V3)
    record = candidate()
    record["tax_coverage"] = {"X": [0], "R": [1], "N": []}
    if not checked:
        data["tax"]["coverage"] = []
    grades, tax = evaluate(data, record)
    line = dict(case_id=IDS[0], status="ok", document_type="receipt", source_kind="phone_photo", pages=1,
                type_correct=True, grades=grades, details={"receipt_tax": tax})
    stats = report.aggregate([line])
    assert f"| Coverage accuracy | {accuracy} |" in report.tax_markdown({"reader": stats})
    final = metrics.final_measures(None, line)
    cells = stages.aggregate([{"candidate": "reader", "measures": {("final", None): final}}])["reader"]["final", None]
    assert stages.tax_cell("tax_coverage_accuracy", cells) == ("3 of 3" if checked else "not checked")
    assert not stages.differences({("final", None): final})
    failed = dict(line, status="error", grades=None)
    assert "receipt_tax" not in report.aggregate([failed])
    assert not set(metrics.final_measures(None, failed)).intersection(metrics.TAX_MEASURES)
    data["tax"].update(lines=[], coverage=[], lines_complete=False)
    assert "tax_lines_extra" not in metrics.tax_measures(evaluate(data, record)[1])
    data["tax"]["lines_complete"] = True
    measures = metrics.tax_measures(evaluate(data, record)[1])
    assert measures["tax_lines_missing"] == {"n": 0, "of": 0}
    assert measures["tax_lines_extra"] == {"n": 2, "of": 2}
    assert measures["tax_lines_expected"] == {"size": 0}


def test_sc37_public_counts_are_path_specific():
    tax = evaluate(receipt(V3), candidate())[1]
    tax["lines"] = dict(expected=7, predicted=8, missing=3, extra=4)
    public = report.tax_summary(tax)
    assert public["lines"] == tax["lines"]
    assert public["components"]["code"] == {"suppressed": True}
    summary = {"candidates": {"reader": {"receipt_tax": public}}}
    assert report.check_summary(summary) == summary
    for parent, key, value in [
        (public["lines"], "extra", 5), (public["components"], "merchant", 3),
        (public["components"]["code"], "checked", 3), (public["marks"], "right", 5),
        (public, "history", "private"), (summary, "receipt_tax", public),
    ]:
        previous = parent.get(key)
        parent[key] = value
        with pytest.raises(ValueError):
            report.check_summary(summary)
        if previous is None:
            del parent[key]
        else:
            parent[key] = previous
