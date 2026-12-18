"""SC-36 wire fixtures independent of the donation writer."""

import json
import zipfile

import pytest

from evals import intake
from evals.corpus import Corpus
from home_manager.core.answers import Answers, empty_answers

V1, V2, V3 = [f"home-manager-answers/{v}" for v in (1, 2, 3)]
IDS = ["1" * 16, "2" * 16, "3" * 16]


def checked(value):
    return {"value": value, "state": "correct"}


def line(code, rate, taxable, amount):
    return {"code": checked(code), "rate_text": checked(rate),
            "taxable_minor": checked(taxable), "amount_minor": checked(amount)}


def receipt(version):
    fields = dict(merchant="STORE", purchase_date="2026-01-01", currency="USD", subtotal_minor=2082,
                  tax_minor=130, tip_minor=None, total_minor=2212)
    if version != V1:
        fields["receipt_kind"] = "general"
    data = dict(format=version, document_type="receipt", fields={key: checked(value) for key, value in fields.items()},
                rows=[dict(description=f"{key} ITEM", line_total_minor=value)
                      for key, value in zip("ABCD", [1000, 500, 382, 200])], rows_state="correct", rows_complete=True)
    if version == V3:
        data["tax"] = dict(marks=[dict(row=i, **checked(x)) for i, x in enumerate("XXRN")],
                           lines=[line("TAX1", "7.750", 1500, 116), line("TAX2", "3.750", 382, 14)],
                           lines_complete=True, coverage=[dict(mark="X", lines=[0]), dict(mark="R", lines=[1]),
                                                          dict(mark="N", lines=[])])
    return data


def bill():
    return dict(format=V3, document_type="bill", fields={key: {} for key in
                ("provider", "issue_date", "due_date", "currency", "amount_due_minor", "total_minor")})


def bundle(path, last, declaration=V3):
    cases = []
    with zipfile.ZipFile(path, "w") as archive:
        for case_id, data, version in zip(IDS, [receipt(V1), receipt(V2), last], [V1, None, declaration]):
            folder = f"cases/{case_id}"
            case = dict(case_id=case_id, original=f"{folder}/original.png", document_type=data["document_type"],
                        source_kind="phone_photo", pages=1, redacted=False)
            if version is not None:
                case["answers_format"] = version
            cases.append(case)
            archive.writestr(case["original"], b"\x89PNG\r\n\x1a\n" + case_id.encode())
            archive.writestr(f"{folder}/answers.json", json.dumps(data))
        archive.writestr("manifest.json", json.dumps(dict(format="home-manager-donation/1", bundle_id="mixed",
                                                        donor="d01", cases=cases)))


@pytest.mark.parametrize("path,value", [
    ("format", "home-manager-answers/4"), ("format", V1), ("format", V2),
    ("tax", None), ("tax.lines_complete", "true"), ("tax.marks.0.state", "verified"),
    ("tax.marks.1.row", 0), ("tax.marks.0.row", -1), ("tax.marks.0.row", 4), ("tax.marks.0.row", False),
    ("tax.marks.0.value", "X"*11), ("tax.marks.0.value", "X\n"), ("tax.coverage.0.mark", "Z"),
    ("tax.coverage.2.mark", " x "), ("tax.coverage.0.lines", [0, 0]), ("tax.coverage.0.lines", [2]),
    ("tax.coverage.0.lines", [True]), ("tax.lines.0.code.private_key", "private_value"),
    ("tax.lines.0.code.value", ""), ("tax.lines.0.code.value", "T"*21), ("tax.lines.0.code.value", None),
    *[("tax.lines.0.rate_text.value", x) for x in ("-1", "100.01", "NaN", "1e1", 7.75)],
    *[("tax.lines.0.amount_minor.value", x) for x in (False, 1.5, -1, 10**15+1, "1")],
    ("tax.lines.0.taxable_minor.value", ...), ("tax.lines.0.code.state", ...), ("tax.coverage", ...),
    ("tax.marks", ...), ("tax.lines", ...), ("tax.lines_complete", ...),
])
def test_bad_last_case_stages_nothing(tmp_path, path, value):
    data = receipt(V3)
    *parents, key = path.split(".")
    obj = data
    for part in parents:
        obj = obj[int(part) if part.isdigit() else part]
    if value is ...:
        del obj[key]
    else:
        obj[key] = value
    with pytest.raises(ValueError):
        Answers.model_validate(data)
    assert_refused(tmp_path, data, data["format"])


def assert_refused(tmp_path, data, version):
    corpus = Corpus.create(tmp_path / "corpus")
    path = tmp_path / "mixed.zip"
    bundle(path, data, version)
    with pytest.raises(ValueError, match=IDS[-1] + r": invalid (tax|format|answers_format)") as error:
        intake.add(corpus, path)
    assert "private" not in str(error.value)
    assert not (corpus.root / "donors").exists()
    assert corpus.manifest()["bundles"] == []


@pytest.mark.parametrize("version", [V2, None])
def test_declaration_required_and_matching(tmp_path, version):
    assert_refused(tmp_path, receipt(V3), version)


def test_receipt_only(tmp_path):
    assert_refused(tmp_path, dict(bill(), tax=receipt(V3)["tax"]), V3)


def test_mixed_retry_and_admission(tmp_path):
    data = receipt(V3)
    data["tax"]["coverage"][0]["lines"] = [2]
    assert_refused(tmp_path, data, V3)
    corpus = Corpus(tmp_path / "corpus")
    path = tmp_path / "mixed.zip"
    bundle(path, receipt(V3))
    original = path.read_bytes()
    assert intake.add(corpus, path) == IDS
    case = corpus.case(IDS[-1])
    staged = case.folder / "answers.json"
    valid = staged.read_bytes()
    for bad, field in [(json.dumps(data), "tax.coverage"), ("{private", "answers.json"), (json.dumps(bill()), "document_type")]:
        staged.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError, match=IDS[-1] + ": invalid " + field) as error:
            intake.admit(corpus, case.id)
        assert "private" not in str(error.value)
        assert corpus.case(case.id).info.status == "pending"
    staged.write_bytes(valid)
    for case_id in IDS:
        intake.admit(corpus, case_id)
    old, ordinary, saved = [case.answers() for case in corpus.cases()]
    assert old.fields["receipt_kind"].state == "unchecked"
    assert old.format == ordinary.format == V2
    assert not old.has_checked_tax() and not ordinary.has_checked_tax() and saved.has_checked_tax()
    assert saved.model_dump() == receipt(V3)
    assert path.read_bytes() == original


@pytest.mark.parametrize("version", [V1, V2])
def test_legacy_roundtrip(version):
    data = receipt(version)
    parsed = Answers.model_validate(data)
    assert "tax" not in parsed.model_dump()
    assert Answers.model_validate(parsed.model_dump()) == parsed
    assert Answers.model_validate_json(parsed.model_dump_json()) == parsed
    with pytest.raises(ValueError):
        Answers.model_validate(dict(data, tax=None))


def test_checked_null_context_and_none():
    data = receipt(V3)
    data.update(rows_state="unchecked", rows_complete=None, fields=dict.fromkeys(data["fields"], {}))
    tax = data["tax"]
    tax.update(lines_complete=False, coverage=[])
    for component in tax["marks"] + [v for item in tax["lines"] for v in item.values()]:
        component["state"] = "unchecked"
    tax["lines"][1]["code"]["value"] = " t ax1 "
    assert not Answers.model_validate(data).has_checked_tax()
    tax["coverage"] = [dict(mark=" x ", lines=[])]
    parsed = Answers.model_validate(data)
    assert parsed.has_checked_tax() and not parsed.checked_fields() and parsed.rows_complete is None
    assert [item.code.value for item in parsed.tax.lines] == ["TAX1", "TAX1"]
    tax.update(coverage=[], lines=[], marks=[dict(row=2, value=None, state="fixed")])
    parsed = Answers.model_validate(data)
    assert parsed.has_checked_tax() and parsed.model_dump()["tax"] == tax
    tax.update(marks=[], lines_complete=True)
    assert Answers.model_validate(data).has_checked_tax()


def test_limits():
    data = receipt(V3)
    data["rows"] = [data["rows"][0]] * 500
    tax = data["tax"]
    tax["marks"] = [dict(row=i, **checked(str(i).zfill(10))) for i in range(500)]
    tax["lines"] = [line("T"*20, "100%", 0, 10**15), line("T", "0", None, None)] * 250
    tax["coverage"] = [dict(mark=m["value"], lines=[]) for m in tax["marks"]]
    tax["coverage"][0]["lines"] = list(range(500))
    assert Answers.model_validate(data).model_dump() == data
    for values in (data["rows"], tax["marks"], tax["lines"], tax["coverage"], tax["coverage"][0]["lines"]):
        values.append(values[0])
        with pytest.raises(ValueError):
            Answers.model_validate(data)
        values.pop()
    for key in ("items", "tax_lines"):
        with pytest.raises(ValueError):
            empty_answers("receipt", {key: [{}]*501})


def test_wire_tag_checked_before_upgrade(tmp_path):
    assert_refused(tmp_path, receipt(V1), V2)


def test_nonreceipt_without_tax(tmp_path):
    path = tmp_path / "mixed.zip"
    bundle(path, bill())
    corpus = Corpus.create(tmp_path / "corpus")
    assert intake.add(corpus, path) == IDS
    parsed = intake.admit(corpus, IDS[-1]).answers()
    assert parsed.document_type == "bill" and not parsed.has_checked_tax()
    assert "tax" not in parsed.model_dump()


def test_explicit_version_and_empty_confirmation():
    data = receipt(V3)
    del data["format"]
    with pytest.raises(ValueError):
        Answers.model_validate(data)
    data["tax"] = dict(marks=[dict(row=i, **checked(None)) for i in range(4)], lines=[], coverage=[], lines_complete=True)
    data["format"] = V3
    parsed = Answers.model_validate_json(json.dumps(data))
    assert parsed.has_checked_tax() and parsed.model_dump() == data
    del data["tax"]
    assert not Answers.model_validate(data).has_checked_tax()
