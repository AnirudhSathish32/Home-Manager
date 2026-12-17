"""The report half of specs/eval-model-servers (SL-10): which candidates the decision ranks (FR-11, SC-11), the note on the "Compared with" line when a candidate's role server changed
(FR-23, SC-23.1 – .8) and the reload sentence of a candidate split across LM Studio and an `openai` server (SC-23.9, S-5).

`run.json` candidate entries come from runs the changed runner wrote on loopback doubles (SC-11's contract: the report tells an own format from a variant by what the runner records,
not by a test-made shape). Where a ranking needs controlled outcomes, the results are synthetic lines written here from a real line of the same run and rebuilt with
`evals.report.rebuild`. Synthetic data only (tests/eval_server_fixtures.py): a synthetic corpus in `tmp_path`, every double started before any request. The network guard is not installed
(`network_guard=False`, as tests/test_evals.py does).
"""

import json
import re
import shutil

import pytest

from evals import report as eval_report
from evals.corpus import Corpus
from evals.graders import grade
from evals.run import load_config, run
from evals.tasks import report as task_report

import eval_model_servers_baseline as base
import eval_server_fixtures as esf
from test_eval_model_servers_run import (REASONER, VISION, captured_with_a, lines_of, mixed, ranked_task_run, replay_candidate,
                                         replay_on_b, run_json, sc25_candidates, script_b, section_of, silent, task_lines, task_run, write_config)

CH6 = json.loads((base.DATA / "ch6.json").read_text(encoding="utf-8"))
CH2 = json.loads((base.DATA / "ch2.json").read_text(encoding="utf-8"))
RANKED_MARK = "Compared, not ranked: "


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    return esf.make_synthetic(tmp_path_factory.mktemp("fx-syn") / "synthetic")


def b2_candidates(url_b):
    """`O`, `A`, `B2` (no format, as `A`) and `P` (spotting on B)."""
    own, plain, spotting = sc25_candidates(url_b)
    return [own, plain, {**plain, "name": "B2"}, spotting]


# --- the real runs the report tests take their run.json entries from ---------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def doc_runs(syn, tmp_path_factory):
    """Two documents runs over FX-SUB: `O`, `A`, `B2`, `P` without `--formats`, and `O`, `A`, `P` with `--formats v7-lines,spans`."""
    work = tmp_path_factory.mktemp("sl10-docs")
    found = {}
    for name, candidates, formats in (("plain", b2_candidates, None), ("variants", sc25_candidates, ["v7-lines", "spans"])):
        corpus = esf.make_sub(syn.root, work / f"sub-{name}")
        with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
            script_b(s)
            replies = base.photo_replies(corpus)
            base.script(s.A, by_schema={"document_transcription": replies * 3, "document_text_spans": base.photo_replies(corpus, format="spans") * 2})
            path = write_config(work / f"{name}.toml", s.A.url, *candidates(s.B.url), sampling="temperature = 0.1")
            found[name] = {"corpus": corpus, "folder": run(corpus, load_config(path), network_guard=False, echo=silent, formats=formats)}
    return found


@pytest.fixture(scope="module")
def task_runs(tmp_path_factory):
    """Two task runs (`transcription` and `receipt_layout`, one case each): `O`, `A`, `B2`, `P` without `--formats`, and the same with `--formats v7-lines`."""
    work = tmp_path_factory.mktemp("sl10-tasks")
    return {"plain": ranked_task_run(work, "plain", b2_candidates), "variants": ranked_task_run(work, "variants", b2_candidates, formats=["v7-lines"])}


def synthetic_documents(found, names, number):
    """A new run folder of the same corpus holding the real run's `run.json` entries of `names` and one passing line per case and candidate; rebuilt. Returns (folder, report text)."""
    corpus, source = found["corpus"], found["folder"]
    manifest = run_json(source)
    folder = corpus.root / "results" / f"2999010{number}T000000000000Z-aaaaaa"
    folder.mkdir()
    manifest = {**manifest, "run_id": folder.name, "candidates": [entry for entry in manifest["candidates"] if entry["name"] in names]}
    manifest.pop("capture", None)  # No stages: the report is the decision and the candidates' sections.
    (folder / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    template = lines_of(source)[0]
    lines = []
    for entry in manifest["candidates"]:
        for case in corpus.cases(("admitted",), "all"):
            answers = case.answers()
            graded = grade(answers, {name: answer.value for name, answer in answers.fields.items()})
            lines.append({**template, "run_id": folder.name, "candidate": entry["name"], "reading_format": entry.get("reading_format", "v7-lines"), "case_id": case.id, "status": "ok",
                          "type_correct": True, "failure": None, "grades": {**graded, "rows": {**graded["rows"], "scored": False}},
                          "details": {**template["details"], "first_try_valid": True, "failure": None}})
    (folder / "results.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    eval_report.rebuild(corpus, folder)
    return folder, (folder / "report.md").read_text(encoding="utf-8"), manifest, lines


def synthetic_tasks(source, names, number):
    """The task counterpart: a run folder beside `source` with the real `run.json` entries of `names` and one passing line per candidate and task; rebuilt."""
    manifest = run_json(source)
    folder = source.parent / f"2999010{number}T000000000000Z-aaaaaa"
    folder.mkdir()
    manifest = {**manifest, "run_id": folder.name, "candidates": [entry for entry in manifest["candidates"] if entry["name"] in names]}
    (folder / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    template = {line["task"]: line for line in task_lines(source)}
    lines = [{**template[task], "run_id": folder.name, "candidate": entry["name"], "status": "ok", "failure": None, "first_try_valid": True,
              "grades": {**template[task]["grades"], "passed": True, "score": 1.0}}
             for entry in manifest["candidates"] for task in manifest["tasks"]]
    (folder / "results.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    task_report.rebuild(folder)
    return folder, (folder / "report.md").read_text(encoding="utf-8"), manifest


def ranking_of(report):
    """The candidates of the decision's ranking table, in rank order."""
    decision = section_of(report, "Decision") or ""
    return [line.split("|")[2].strip() for line in decision.splitlines() if re.match(r"\| \d+ \|", line)]


def documents_rows(manifest, lines):
    results = {entry["name"]: eval_report.aggregate([line for line in lines if line["candidate"] == entry["name"]]) for entry in manifest["candidates"]}
    return [row["name"] for row in eval_report.decision_rows(manifest, results)]


# --- SC-11: documents report -------------------------------------------------------------------------------------------------------------------------------------------

def test_sc11_1_the_documents_decision_ranks_a_and_b2_and_lists_p_as_compared_not_ranked_with_no_row_for_p(doc_runs):
    _, report, manifest, lines = synthetic_documents(doc_runs["plain"], ["A", "B2", "P"], 1)
    assert documents_rows(manifest, lines) == ["A", "B2"]
    assert sorted(ranking_of(report)) == ["A", "B2"]
    assert f"{RANKED_MARK}P (a reading format other than v7-lines, or a --formats variant)." in section_of(report, "Decision")
    assert "Format comparison" not in report


def test_sc11_2_every_candidate_a_variant_or_of_another_own_format_gives_todays_format_comparison_block_byte_for_byte(doc_runs):
    _, report, manifest, lines = synthetic_documents(doc_runs["variants"], ["A@v7-lines", "A@spans", "P"], 2)
    assert documents_rows(manifest, lines) == []
    assert "\n".join(eval_report.format_decision()) in report and "**Format comparison: no model is ranked.**" in report
    assert RANKED_MARK not in report and "| Rank |" not in report
    _, only_p, _, _ = synthetic_documents(doc_runs["plain"], ["P"], 3)  # An own format other than v7-lines alone is the same block.
    assert "\n".join(eval_report.format_decision()) in only_p and RANKED_MARK not in only_p


def test_sc11_3_an_own_v7_lines_candidate_beside_a_is_ranked_with_it_and_neither_is_compared_not_ranked(doc_runs):
    _, report, manifest, lines = synthetic_documents(doc_runs["plain"], ["O", "A"], 4)
    assert documents_rows(manifest, lines) == ["O", "A"]
    assert sorted(ranking_of(report)) == ["A", "O"] and RANKED_MARK not in report and "Format comparison" not in report


def test_sc11_5_o_and_p_only_is_not_the_format_comparison_block_o_is_ranked_and_p_is_compared_not_ranked(doc_runs):
    _, report, manifest, lines = synthetic_documents(doc_runs["plain"], ["O", "P"], 5)
    assert documents_rows(manifest, lines) == ["O"] and ranking_of(report) == ["O"]
    assert "Format comparison" not in report and f"{RANKED_MARK}P (" in report


def test_sc11_6_o_beside_a_at_v7_lines_ranks_o_and_leaves_the_formats_variant_compared_not_ranked(doc_runs):
    _, report, manifest, lines = synthetic_documents(doc_runs["variants"], ["O", "A@v7-lines"], 6)
    assert manifest["formats"] == ["v7-lines", "spans"] and documents_rows(manifest, lines) == ["O"]
    assert ranking_of(report) == ["O"] and f"{RANKED_MARK}A@v7-lines (" in report and "Format comparison" not in report


def test_sc11_a_variant_of_a_candidate_that_also_ran_without_its_schema_stays_unranked_for_its_schema_and_is_not_listed_as_compared(doc_runs):
    manifest = run_json(doc_runs["variants"]["folder"])
    plain = {**manifest, "formats": ["v7-lines"], "candidates": [{"name": "A@v7-lines", "reading_format": "v7-lines"}, {"name": "A@v7-lines@no-schema", "reading_format": "v7-lines",
                                                                                                                            "schema_enforced": False}]}
    assert not eval_report.format_ranked(plain["candidates"][1], plain) and eval_report.format_run(plain)  # The suffix is not read as another format.
    mixed_run = {**plain, "candidates": [{"name": "O", "reading_format": "v7-lines"}, *plain["candidates"]]}
    assert eval_report.compared_not_ranked(mixed_run) == [f"{RANKED_MARK}A@v7-lines (a reading format other than v7-lines, or a --formats variant).", ""]


# --- SC-11.4: the task report -------------------------------------------------------------------------------------------------------------------------------------------

def leaderboard(report):
    return {line.split("|")[1].strip(): line.split("|")[2].strip() for line in section_of(report, "Leaderboard").splitlines() if line.startswith("| ") and "---" not in line and not line.startswith("| Candidate")}


def test_sc11_4_the_task_report_ranks_the_same_candidates_and_shows_not_ranked_for_the_others(task_runs):
    source = task_runs["plain"]
    _, report, _ = synthetic_tasks(source, ["A", "B2", "P"], 1)  # .1
    cells = leaderboard(report)
    assert re.fullmatch(r"\d+\.\d%", cells["A"]) and re.fullmatch(r"\d+\.\d%", cells["B2"]) and cells["P"] == "not ranked"
    assert f"{RANKED_MARK}P (a reading format other than v7-lines, or a --formats variant)." in section_of(report, "Decision") and "Format comparison" not in report
    _, report, _ = synthetic_tasks(task_runs["variants"], ["A@v7-lines", "B2@v7-lines", "P"], 2)  # .2: every candidate a variant or another format.
    assert "\n".join(eval_report.format_decision()) in report and set(leaderboard(report).values()) == {"not ranked"} and RANKED_MARK not in report
    _, report, _ = synthetic_tasks(source, ["O", "A"], 3)  # .3
    assert all(re.fullmatch(r"\d+\.\d%", cell) for cell in leaderboard(report).values()) and RANKED_MARK not in report
    _, report, _ = synthetic_tasks(source, ["O", "P"], 4)  # .5
    assert re.fullmatch(r"\d+\.\d%", leaderboard(report)["O"]) and leaderboard(report)["P"] == "not ranked"
    assert "Format comparison" not in report and f"{RANKED_MARK}P (" in report
    _, report, _ = synthetic_tasks(task_runs["variants"], ["O", "A@v7-lines"], 5)  # .6
    cells = leaderboard(report)
    assert re.fullmatch(r"\d+\.\d%", cells["O"]) and cells["A@v7-lines"] == "not ranked" and f"{RANKED_MARK}A@v7-lines (" in report


def test_sc11_the_task_decision_rows_follow_the_same_rule(task_runs):
    manifest = run_json(task_runs["variants"])
    stats = {(entry["name"], task): {"runs": 1, "valid": 1, "money_errors": 0, "passed": 1, "cases": 1, "repeats": 1, "pass_all": 1, "score": 1.0, "latency": [0.1]}
             for entry in manifest["candidates"] for task in ("transcription",)}
    assert [row["name"] for row in task_report.decision_rows(manifest, stats, {})] == ["O"]
    plain = run_json(task_runs["plain"])
    stats = {(entry["name"], "transcription"): value for entry in plain["candidates"] for value in [stats[("O", "transcription")]]}
    assert [row["name"] for row in task_report.decision_rows(plain, stats, {})] == ["O", "A", "B2"]


# --- SC-23: a server change is noted ---------------------------------------------------------------------------------------------------------------------------------

def x_config(path, url_a, **extra):
    return write_config(path, url_a, {"name": "X", "vision": VISION, "reasoning": REASONER, **extra}, sampling="temperature = 0.1")


def x_openai(path, url_a, url_b, **extra):
    """`X` with vision `paddle-ocr-vl` on B `openai`, reasoning on A (a split candidate: the reload sentence applies)."""
    return x_config(path, url_a, vision="paddle-ocr-vl", vision_url=url_b, vision_provider="openai", **extra)


def doc_run(corpus, path):
    return run(corpus, load_config(path), network_guard=False, echo=silent)


def compared_line(report, name=None):
    """The "Compared with" line of a documents report section (`name`'s, or the first)."""
    text = section_of(report, name) if name else report
    found = [line for line in text.splitlines() if line.startswith("Compared with ")]
    assert found, "no Compared with line"
    return found[0]


@pytest.fixture(scope="module")
def changes(syn, tmp_path_factory):
    """SC-23.1, .4, .6, .9: documents runs in one corpus, one after another. r1 `X` on A (`lmstudio`); r2 `X`'s vision on B (`openai`); r3 `X` (thinking off, temperature 0, the same
    servers) beside a new `Y`; r4 `Y` alone."""
    work = tmp_path_factory.mktemp("sl10-sc23")
    corpus = esf.make_sub(syn.root, work / "sub")
    found = {"corpus": corpus, "work": work}
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        script_b(s, 60)
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(corpus) * 6})
        found["urls"] = (s.A.url, s.B.url)
        found["r1"] = doc_run(corpus, x_config(work / "r1.toml", s.A.url))
        found["r2"] = doc_run(corpus, x_openai(work / "r2.toml", s.A.url, s.B.url))
        found["r3"] = doc_run(corpus, write_config(work / "r3.toml", s.A.url, {"name": "X", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reasoning": REASONER,
                                                                                    "vision_thinking": False, "temperature": 0}, {"name": "Y", "vision": VISION, "reasoning": REASONER},
                                                  sampling="temperature = 0.1"))
        found["r4"] = doc_run(corpus, write_config(work / "r4.toml", s.A.url, {"name": "Y", "vision": VISION, "reasoning": REASONER}, sampling="temperature = 0.1"))
    return found


def test_sc23_1_x_notes_vision_from_a_lmstudio_to_b_openai_and_no_note_for_reasoning(changes):
    url_a, url_b = changes["urls"]
    report = (changes["r2"] / "report.md").read_text(encoding="utf-8")
    line = compared_line(report, "X")
    assert f"Compared with {changes['r1'].name}: " in line
    assert line.endswith(f" Servers changed: vision from {url_a} (lmstudio) to {url_b} (openai).") and line.count("Servers changed") == 1 and "reasoning" not in line
    assert "Servers changed" not in section_of(report, "X").replace(line, "")


def test_sc23_4_summary_json_is_byte_identical_with_and_without_the_note_and_the_allowed_keys_are_ch6s(changes, tmp_path):
    folder = changes["r2"]
    assert "Servers changed" in (folder / "report.md").read_text(encoding="utf-8")
    kept = (folder / "summary.json").read_bytes()
    alone = Corpus(esf.make_sub(changes["corpus"].root, tmp_path / "alone").root)  # The same run with no earlier run in its corpus: no previous run, no note.
    copy = alone.root / "results" / folder.name
    shutil.copytree(folder, copy)
    eval_report.rebuild(alone, copy)
    assert "Compared with" not in (copy / "report.md").read_text(encoding="utf-8") and (copy / "summary.json").read_bytes() == kept
    eval_report.rebuild(changes["corpus"], folder)  # And again where the previous run is: still the same bytes, the same report.
    assert (folder / "summary.json").read_bytes() == kept and "Servers changed" in (folder / "report.md").read_text(encoding="utf-8")
    assert sorted(eval_report.allowed_keys()) == sorted([*CH6["allowed_keys"], "no_donated_reading"])  # donate-raw-replies HD-3/E2: CH6's keys plus exactly this one
    assert "Servers changed" not in kept.decode("utf-8")


def test_sc23_6_a_change_of_thinking_or_temperature_alone_is_not_noted_and_a_candidate_in_one_run_only_gets_no_note_and_no_error(changes):
    report = (changes["r3"] / "report.md").read_text(encoding="utf-8")
    assert compared_line(report, "X").startswith(f"Compared with {changes['r2'].name}: ") and "Servers changed" not in report
    assert "Temperature: 0 (this candidate's own; the run's is 0.1)." in section_of(report, "X") and "emperature" not in section_of(report, "Y")
    assert compared_line(report, "Y").startswith("Compared with ")  # `Y` is new: it has the line (a previous run exists) and no note.
    gone = (changes["r4"] / "report.md").read_text(encoding="utf-8")  # `X` is absent from r4: nothing to compare, nothing raised.
    assert "## X" not in gone and "Servers changed" not in gone and compared_line(gone, "Y").startswith(f"Compared with {changes['r3'].name}: ")


@pytest.fixture(scope="module")
def provider_only(syn, tmp_path_factory):
    """SC-23.7: `X`'s vision on A2's URL as `lmstudio`, then the same URL as `openai`."""
    work = tmp_path_factory.mktemp("sl10-sc23-7")
    corpus = esf.make_sub(syn.root, work / "sub")
    with esf.servers(("A", "A2")) as s:
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(corpus) * 2})
        base.script(s.A2, by_schema={"document_transcription": base.photo_replies(corpus) * 2})
        first = doc_run(corpus, x_config(work / "p1.toml", s.A.url, vision_url=s.A2.url))
        second = doc_run(corpus, x_config(work / "p2.toml", s.A.url, vision_url=s.A2.url, vision_provider="openai"))
        return {"first": first, "second": second, "urls": (s.A.url, s.A2.url)}


def test_sc23_7_a_provider_only_change_is_noted_with_the_same_url_on_both_sides(provider_only):
    url_a, url_a2 = provider_only["urls"]
    line = compared_line((provider_only["second"] / "report.md").read_text(encoding="utf-8"), "X")
    assert line.endswith(f" Servers changed: vision from {url_a2} (lmstudio) to {url_a2} (openai).") and "reasoning" not in line


@pytest.fixture(scope="module")
def todays_changes(syn, tmp_path_factory):
    """SC-23.2, .3: CH-2's documents run (no `roles`) kept in a corpus beside a run of today's config: once on the same `[server] base_url` (A's own port restored in the kept files),
    once with the kept run on another port."""
    work = tmp_path_factory.mktemp("sl10-sc23-2")
    found = {}
    for name in ("same", "moved"):
        corpus = esf.make_sub(syn.root, work / f"sub-{name}")
        with esf.servers(("A",)) as s:
            old = corpus.root / "results" / "20260101T000000000000Z-000000"
            old.mkdir(parents=True)
            port = s.A.url.split(":")[-1].split("/")[0] if name == "same" else "1"
            for file in ("run.json", "results.jsonl"):
                text = (base.DATA / "ch2_runs" / "documents" / file).read_text(encoding="utf-8")
                (old / file).write_text(text.replace("127.0.0.1:PORT", f"127.0.0.1:{port}"), encoding="utf-8", newline="\n")
            before = esf.tree_of(old)
            config = load_config(esf.config_today(work / f"{name}.toml", s.A.url))
            base.script(s.A, by_schema={"document_transcription": base.photo_replies(corpus)})
            folder = run(corpus, config, network_guard=False, echo=silent)
            found[name] = {"folder": folder, "old": old, "urls": (s.A.url, f"http://127.0.0.1:{port}/v1"), "unchanged": esf.tree_of(old) == before}
    return found


def test_sc23_2_a_run_from_before_per_role_servers_read_on_the_same_base_url_and_lmstudio_gives_no_note(todays_changes):
    found = todays_changes["same"]
    assert found["urls"][0] == found["urls"][1]
    report = (found["folder"] / "report.md").read_text(encoding="utf-8")
    assert "roles" not in json.loads((found["old"] / "run.json").read_text(encoding="utf-8"))["candidates"][0]
    assert compared_line(report).startswith(f"Compared with {found['old'].name}: ") and "Servers changed" not in report and found["unchanged"]


def test_sc23_3_a_moved_base_url_alone_is_noted_for_each_role_on_it_vision_then_reasoning(todays_changes):
    found = todays_changes["moved"]
    new, old = found["urls"][0], found["urls"][1]
    line = compared_line((found["folder"] / "report.md").read_text(encoding="utf-8"))
    assert line.endswith(f" Servers changed: vision from {old} (lmstudio) to {new} (lmstudio); reasoning from {old} (lmstudio) to {new} (lmstudio).") and found["unchanged"]


# --- SC-23.5: the task report ---------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def task_changes(tmp_path_factory):
    """SC-23.5: two task runs in one `--out` folder, `X`'s vision on A `lmstudio` and then on B `openai`; both read the same replies, so nothing newly fails or passes."""
    work = tmp_path_factory.mktemp("sl10-sc23-5")
    replies = base.task_replies()
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        s.B.state["models"] = ["paddle-ocr-vl"]
        s.B.state["raw_outputs"] = [json.dumps(reply) for reply in replies] * 2
        base.script(s.A, by_schema={"document_transcription": replies * 2})
        tasks = ["transcription", "receipt_layout"]
        first = task_run(x_config(work / "t1.toml", s.A.url), tasks, work / "out")
        second = task_run(x_openai(work / "t2.toml", s.A.url, s.B.url), tasks, work / "out")
        return {"first": first, "second": second, "urls": (s.A.url, s.B.url)}


def test_sc23_5_the_task_report_prints_the_candidates_compared_with_line_once_with_the_note_though_nothing_changed(task_changes):
    url_a, url_b = task_changes["urls"]
    report = (task_changes["second"] / "report.md").read_text(encoding="utf-8")
    note = f"Servers changed: vision from {url_a} (lmstudio) to {url_b} (openai)."
    lines = [line for line in report.splitlines() if "compared with" in line]
    assert lines == [f"X compared with {task_changes['first'].name}: newly failing none; newly passing none. {note}"]
    assert report.index(lines[0]) < report.index("## receipt_layout")  # On the first task section it has results in.
    assert "Servers changed" not in (task_changes["first"] / "report.md").read_text(encoding="utf-8")


def test_sc23_5_the_task_report_of_a_run_with_no_change_prints_no_compared_with_line_when_nothing_changed(task_changes, tmp_path):
    folder = task_changes["second"]
    copy = tmp_path / "out" / "20991231T000000000000Z-bbbbbb"
    shutil.copytree(folder.parent / task_changes["first"].name, tmp_path / "out" / task_changes["first"].name)
    shutil.copytree(folder, copy)
    manifest = json.loads((copy / "run.json").read_text(encoding="utf-8"))
    first = json.loads((tmp_path / "out" / task_changes["first"].name / "run.json").read_text(encoding="utf-8"))
    manifest["candidates"] = first["candidates"]  # The same servers as the earlier run.
    (copy / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    task_report.rebuild(copy)
    assert "compared with" not in (copy / "report.md").read_text(encoding="utf-8")  # As today: the line is printed only when something changed.


# --- SC-23.8, .9: replays have none; a split candidate's timing sentence --------------------------------------------------------------------------------------------

RELOAD = "Wall time includes a model reload per case: LM Studio is emptied before each request to "


@pytest.fixture(scope="module")
def mixed_run(syn, tmp_path_factory):
    """FX-CFG-MIX over FX-SUB: `M` (vision B `openai` in spotting, reasoning A) and `L` (LM Studio only)."""
    work = tmp_path_factory.mktemp("sl10-sc23-9")
    corpus = esf.make_sub(syn.root, work / "sub")
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        script_b(s)
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(corpus)})
        path = write_config(work / "mix.toml", s.A.url, mixed(s.B.url), {"name": "L", "vision": VISION, "reasoning": REASONER}, sampling="temperature = 0.1")
        folder = doc_run(corpus, path)
        return {"corpus": corpus, "folder": folder, "urls": (s.A.url, s.B.url), "work": work}


def test_sc23_9_the_sentence_is_in_ms_section_once_naming_bs_url_and_not_in_ls(mixed_run):
    url_b = mixed_run["urls"][1]
    report = (mixed_run["folder"] / "report.md").read_text(encoding="utf-8")
    assert report.count("Wall time includes") == 1 and f"{RELOAD}{url_b}." in section_of(report, "M") and "Wall time includes" not in section_of(report, "L")
    assert "Wall time includes" not in report.split("\n## M\n")[0]


def test_sc23_9_a_candidate_whose_roles_are_all_lmstudio_or_all_openai_or_only_one_role_gets_none(mixed_run, tmp_path):
    entry = run_json(mixed_run["folder"])["candidates"][0]
    manifest = run_json(mixed_run["folder"])
    on_b = {"url": entry["roles"]["vision"]["url"], "provider": "openai", "thinking": None}
    on_a = {"url": entry["roles"]["reasoning"]["url"], "provider": "lmstudio", "thinking": None}
    for roles in ({"vision": on_a, "reasoning": on_a}, {"vision": on_b, "reasoning": {**on_b, "thinking": False}}, {"vision": on_b}, {"reasoning": on_a}):
        assert eval_report.reload_note({**entry, "roles": roles}, manifest) is None, roles
    assert eval_report.reload_note({**entry, "roles": {"vision": on_b, "reasoning": on_a}}, manifest) == f"{RELOAD}{on_b['url']}."
    assert eval_report.reload_note({**entry, "roles": {"vision": on_a, "reasoning": on_b}}, manifest) == f"{RELOAD}{on_b['url']}."
    assert eval_report.reload_note({k: v for k, v in entry.items() if k != "roles"}, manifest) is None  # A run from before per-role servers: all on `base_url`, `lmstudio`.
    other = Corpus(esf.make_sub(mixed_run["corpus"].root, tmp_path / "sub").root)  # And in a report, where the same rule picks the section.
    folder = other.root / "results" / mixed_run["folder"].name
    shutil.copytree(mixed_run["folder"], folder)
    edited = {**manifest, "candidates": [{**entry, "roles": {"vision": on_b, "reasoning": {**on_b, "thinking": False}}}, *manifest["candidates"][1:]]}
    (folder / "run.json").write_text(json.dumps(edited), encoding="utf-8")
    eval_report.rebuild(other, folder)
    assert "Wall time includes" not in (folder / "report.md").read_text(encoding="utf-8")


def test_sc23_9_the_summary_is_byte_identical_with_and_without_the_sentence_and_the_rest_of_the_report_is_the_same(mixed_run, tmp_path):
    folder = mixed_run["folder"]
    with_sentence = ((folder / "summary.json").read_bytes(), (folder / "report.md").read_text(encoding="utf-8"))
    assert RELOAD in with_sentence[1]
    other = Corpus(esf.make_sub(mixed_run["corpus"].root, tmp_path / "sub").root)
    copy = other.root / "results" / folder.name
    shutil.copytree(folder, copy)
    manifest = run_json(copy)
    reasoning = manifest["candidates"][0]["roles"]["reasoning"]
    manifest["candidates"][0]["roles"]["reasoning"] = {**reasoning, "provider": "openai"}  # M is no longer split: no sentence.
    (copy / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    eval_report.rebuild(other, copy)
    without = ((copy / "summary.json").read_bytes(), (copy / "report.md").read_text(encoding="utf-8"))
    assert RELOAD not in without[1] and without[0] == with_sentence[0]
    assert re.sub(re.escape(RELOAD) + r"[^\n]*\n\n", "", with_sentence[1]) == without[1]  # Only the sentence's own paragraph differs.


def test_sc23_9_todays_config_gives_ch2s_report_and_summary(syn, tmp_path):
    from test_eval_model_servers_run import sc01_documents
    sub = esf.make_sub(syn.root, tmp_path / "sub")
    _, _, found, _ = sc01_documents(tmp_path, sub)
    assert found["report"] == CH2["documents"]["report"] and "Wall time includes" not in found["report"] and found["summary"] == CH2["documents"]["summary"]


def test_sc23_9_a_split_candidate_in_an_earlier_run_still_gets_one_sentence_beside_the_note(changes):
    report = (changes["r2"] / "report.md").read_text(encoding="utf-8")  # `X` of r2 is vision B `openai`, reasoning A `lmstudio`.
    assert report.count(RELOAD) == 1 and f"{RELOAD}{changes['urls'][1]}." in section_of(report, "X")
    assert "Wall time includes" not in (changes["r1"] / "report.md").read_text(encoding="utf-8")  # `lmstudio` only.


def test_sc23_9_the_task_report_never_carries_the_sentence(task_changes):
    assert "Wall time includes" not in (task_changes["second"] / "report.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def replayed_on_b(syn, tmp_path_factory):
    """SC-20's reasoning replay: the baseline read on A, the replay's reasoning on B `openai` (the entry carries the baseline's vision role beside it)."""
    work = tmp_path_factory.mktemp("sl10-sc23-8")
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        corpus, baseline = captured_with_a(syn, work, s)
        folder = replay_on_b(corpus, baseline, replay_candidate(s, work))
        return {"folder": folder, "baseline": baseline, "corpus": corpus}


def test_sc23_8_and_9_a_reasoning_replay_has_no_compared_with_line_no_note_and_no_reload_sentence_though_its_entry_reads_as_split(replayed_on_b):
    manifest = run_json(replayed_on_b["folder"])
    entry = manifest["candidates"][0]
    assert {role["provider"] for role in eval_report.roles_of(entry, manifest).values()} == {"lmstudio", "openai"}  # Only the gate keeps the sentence out.
    assert manifest["replay_of"] and eval_report.reload_note(entry, manifest) is None
    report = (replayed_on_b["folder"] / "report.md").read_text(encoding="utf-8")
    assert "Compared with" not in report and "Servers changed" not in report and "Wall time includes" not in report
    assert "Wall time includes" not in (replayed_on_b["baseline"] / "report.md").read_text(encoding="utf-8")


def test_sc23_roles_of_a_run_from_before_per_role_servers_is_each_named_role_on_the_runs_base_url_with_lmstudio():
    entry, manifest = {"name": "X", "vision": "v", "reasoning": ""}, {"base_url": "http://127.0.0.1:1234/v1/"}
    assert eval_report.roles_of(entry, manifest) == {"vision": {"url": "http://127.0.0.1:1234/v1", "provider": "lmstudio"}}
    assert eval_report.roles_of({**entry, "roles": {"vision": {"url": "u", "provider": "openai"}}}, manifest) == {"vision": {"url": "u", "provider": "openai"}}
    before = {"candidates": [{"name": "X", "vision": "v", "reasoning": "r"}], "base_url": "http://127.0.0.1:1234/v1"}
    now = {"candidates": [{"name": "X", "vision": "v", "reasoning": "r", "roles": {"vision": {"url": "http://127.0.0.1:1234/v1", "provider": "lmstudio", "thinking": None},
                                                                                    "reasoning": {"url": "http://127.0.0.1:2/v1", "provider": "openai", "thinking": False}}}],
           "base_url": "http://127.0.0.1:1234/v1"}
    assert eval_report.server_notes(now, before) == {"X": "Servers changed: reasoning from http://127.0.0.1:1234/v1 (lmstudio) to http://127.0.0.1:2/v1 (openai)."}
    assert eval_report.server_notes(before, before) == {} and eval_report.server_notes(now, now) == {}


# --- Code review round 1, R-6: the task report discloses a candidate's own temperature ----------------------------------------------------------------------------------

def test_sl12_r6_the_task_report_names_a_candidate_whose_temperature_differs_from_the_runs_once_and_no_other(tmp_path):
    """FR-08: `X` runs at temperature 0 against the run's 0.1, `L` and `E` do not differ (`E` sets the run's own value), so only `X` is named, once, in the documents report's words."""
    with esf.servers(("A",)) as s:
        replies = base.task_replies()
        base.script(s.A, by_schema={"document_transcription": replies * 3})
        models = {"vision": VISION, "reasoning": REASONER}
        path = write_config(tmp_path / "t.toml", s.A.url, {"name": "X", **models, "temperature": 0}, {"name": "L", **models}, {"name": "E", **models, "temperature": 0.1},
                            sampling="temperature = 0.1")
        folder = task_run(path, ["transcription"], tmp_path / "out")
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert [line for line in report.splitlines() if "Temperature:" in line] == ["X: Temperature: 0 (this candidate's own; the run's is 0.1)."]
    assert "Sampling: temperature 0.1," in report
