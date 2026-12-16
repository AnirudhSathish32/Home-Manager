"""Item 4: ranking. SC-25 (O own v7-lines, A no format, P spotting), SC-11 (A, B2, P), SC-08 (A, P with --formats v7-lines,spans in the task suite)."""
import json, re, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.tasks import TASKS
from model_server import vision_answer

ids = h.sub_ids()
def photo(): return [fx.vision_reply(c) for c in ids]
def task_replies():
    t = TASKS["transcription"].cases()[0]; l = TASKS["receipt_layout"].cases()[0]; rows = l["expected"]["rows"]
    return [vision_answer(t["expected"]["text"].split("\n")), vision_answer([" ".join(c["text"] for c in r["cells"]) for r in rows], [r["indent"] for r in rows])]
R = {}
n = [0]

def excerpt(path, pats, width=1):
    lines = Path(path).read_text().splitlines()
    out = []
    for i, l in enumerate(lines):
        if any(re.search(p, l) for p in pats):
            out.append(l[:400])
    return out

def mk(s):
    P = {"name": "P", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting", "temperature": 0, "reasoning": "synthetic-reasoner"}
    Ac = {"name": "A", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}
    O = {"name": "O", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner", "reading_format": "v7-lines"}
    B2 = {"name": "B2", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}
    return P, Ac, O, B2

with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    P, Ac, O, B2 = mk(s)
    # ---- SC-25.1 documents: O, A, P
    n[0] += 1
    cfg = h.write_config(h.WORK / "rank1.toml", s.A.url, O, Ac, P, sampling="temperature = 0.1")
    h.script(s.A, by_schema={"document_transcription": photo() * 2}); h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 20)
    args = ["--corpus", h.CORPUS, "--config", cfg, *h.case_args(ids)]
    res = h.cli("evals.run", *args); h.record("07-1", "documents-O-A-P", mask, ["evals.run", *args], res)
    f1 = h.newest_run(h.CORPUS / "results")
    R["SC-25.1 documents"] = {"exit": res[0], "report_lines": [mask(x) for x in excerpt(f1 / "report.md", [r"[Rr]anked", r"Format comparison", r"[Dd]ecision", r"^## ", r"^### ", r"[Ww]inner", r"passes the gate"])][:40]}
    # ---- SC-11 documents: A, B2, P
    cfg = h.write_config(h.WORK / "rank2.toml", s.A.url, Ac, B2, P, sampling="temperature = 0.1")
    h.script(s.A, by_schema={"document_transcription": photo() * 3}); h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 20)
    args = ["--corpus", h.CORPUS, "--config", cfg, *h.case_args(ids)]
    res = h.cli("evals.run", *args); h.record("07-2", "documents-A-B2-P", mask, ["evals.run", *args], res)
    f2 = h.newest_run(h.CORPUS / "results")
    R["SC-11 documents"] = {"exit": res[0], "report_lines": [mask(x) for x in excerpt(f2 / "report.md", [r"[Rr]anked", r"Format comparison", r"[Dd]ecision", r"[Ww]inner", r"passes the gate"])][:40]}
    # ---- SC-25.3 task run with --formats v7-lines on O, A, P
    out = h.WORK / "rank-tasks"; shutil.rmtree(out, ignore_errors=True)
    cfg = h.write_config(h.WORK / "rank3.toml", s.A.url, O, Ac, P, sampling="temperature = 0.1")
    h.script(s.A, by_schema={"document_transcription": task_replies() * 3}); h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 20)
    args = ["--config", cfg, "--tasks", "transcription,receipt_layout", "--limit", "1", "--formats", "v7-lines", "--out", out]
    res = h.cli("evals.tasks", *args); h.record("07-3", "tasks-O-A-P-formats-v7", mask, ["evals.tasks", *args], res)
    f3 = h.newest_run(out)
    run3 = json.loads((f3 / "run.json").read_text())
    R["SC-25.3 tasks"] = {"exit": res[0], "variants": [c["name"] for c in run3["candidates"]], "stdout": mask(res[1]).splitlines()[:8],
                          "report_lines": [mask(x) for x in excerpt(f3 / "report.md", [r"[Rr]anked", r"Format comparison", r"[Dd]ecision", r"[Ww]inner", r"passes the gate", r"not ranked"])][:40]}
    # ---- SC-08 tasks: A and P, --formats v7-lines,spans
    out = h.WORK / "rank-tasks2"; shutil.rmtree(out, ignore_errors=True)
    cfg = h.write_config(h.WORK / "rank4.toml", s.A.url, Ac, P, sampling="temperature = 0.1")
    h.script(s.A, by_schema={"document_transcription": task_replies() * 2, "document_text_spans": [fx.spans_reply("x")] if False else []}); h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 20)
    # spans replies for A@spans: any spans-shaped answer (the by_schema key is the spans schema name)
    from model_server import spans_answer
    spans = spans_answer([("Bottled Water 2.50", [10, 10, 990, 30]), ("Total 2.50", [10, 30, 990, 50])])
    s.A.state["by_schema"]["document_text_spans"] = [spans, spans]
    args = ["--config", cfg, "--tasks", "transcription,receipt_layout", "--limit", "1", "--formats", "v7-lines,spans", "--out", out]
    res = h.cli("evals.tasks", *args); h.record("07-4", "tasks-A-P-formats-v7-spans", mask, ["evals.tasks", *args], res)
    f4 = h.newest_run(out)
    run4 = json.loads((f4 / "run.json").read_text())
    reqs_B = [json.loads(e[4]) for e in s.order.posts(0, "B")]
    R["SC-08 tasks"] = {"exit": res[0], "variants": [c["name"] for c in run4["candidates"]], "stdout": mask(res[1]).splitlines()[:9],
                        "P_requests_are_spotting": all([p["text"] for p in b["messages"][0]["content"] if p["type"] == "text"] == ["Spotting:"] for b in reqs_B[-2:]),
                        "report_lines": [mask(x) for x in excerpt(f4 / "report.md", [r"[Rr]anked", r"Format comparison", r"[Dd]ecision", r"[Ww]inner", r"passes the gate", r"not ranked"])][:40],
                        "P_lines_reading_format": sorted({(json.loads(l)["candidate"], json.loads(l)["reading_format"], json.loads(l)["prompt_version"]) for l in (f4 / "results.jsonl").read_text().splitlines()})}
h.write_json("07", "ranking", R, mask)
print(json.dumps(R, indent=1)[:9000])
