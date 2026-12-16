"""Item 4 / SC-23, SC-07 (report), SC-19, SC-10: server-change note, reload-per-case sentence, temperature line, dry-run lines. Fresh synthetic corpus so 'previous run' is controlled."""
import json, re, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.tasks import TASKS
from model_server import vision_answer

C23 = h.WORK / "corpus23"
if C23.exists(): shutil.rmtree(C23)
subprocess.run([h.PY, "-m", "evals.synthetic", str(C23)], cwd=h.REPO, check=True, capture_output=True)
from evals.corpus import Corpus
c1, c2, _ = esf.sub_cases(Corpus(C23))
ids = [c1, c2]
def photo(): return [fx.vision_reply(c) for c in ids]
def task_replies():
    t = TASKS["transcription"].cases()[0]; l = TASKS["receipt_layout"].cases()[0]; rows = l["expected"]["rows"]
    return [vision_answer(t["expected"]["text"].split("\n")), vision_answer([" ".join(c["text"] for c in r["cells"]) for r in rows], [r["indent"] for r in rows])]
R = {}
def compared(folder):
    return [l for l in (Path(folder) / "report.md").read_text().splitlines() if l.startswith("Compared with")]
def newest(root): return h.newest_run(root)

with esf.servers(("A", "A2", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    def X(vision, vurl=None, vprov=None, reasoning="synthetic-reasoner", rurl=None, **kw):
        d = {"name": "X", "vision": vision, "reasoning": reasoning}
        if vurl: d["vision_url"] = vurl
        if vprov: d["vision_provider"] = vprov
        if rurl: d["reasoning_url"] = rurl
        return {**d, **kw}
    def docs(num, name, base, cands, pre=False, extra=(), spot=False):
        cfg = h.write_config(h.WORK / f"n23-{num}.toml", base, *cands, sampling="temperature = 0.1")
        h.script(s.A, by_schema={"document_transcription": photo() * 3}); h.script(s.A2, by_schema={"document_transcription": photo() * 3})
        h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 30)
        args = ["--corpus", C23, "--config", cfg, *h.case_args(ids), *extra]
        res = h.cli("evals.run", *args, pre=pre); h.record(f"07-{num}", name, mask, ["evals.run", *args], res)
        return res, newest(C23 / "results")
    # R0: the pre-feature code, X on A. R1: this code, same config: no note.
    res, r0 = docs("10", "n23-R0-pre-feature-X-on-A", s.A.url, [X("synthetic-vision")], pre=True)
    res, r1 = docs("11", "n23-R1-X-on-A-again", s.A.url, [X("synthetic-vision")])
    R["R1 vs pre-feature R0 (same server+provider)"] = {"compared_lines": [mask(x) for x in compared(r1)], "R0_has_roles": "roles" in json.loads((r0 / "run.json").read_text())["candidates"][0]}
    # R2: only [server] base_url changed (A -> A2), both roles on it
    res, r2 = docs("12", "n23-R2-base-url-A-to-A2", s.A2.url, [X("synthetic-vision")])
    R["R2 base_url A->A2"] = {"compared_lines": [mask(x) for x in compared(r2)]}
    # R3: vision moves to B openai (spotting), reasoning on A2
    res, r3 = docs("13", "n23-R3-vision-A2-to-B-openai", s.A2.url, [X("paddle-ocr-vl", s.B.url, "openai", reading_format="spotting")])
    R["R3 vision A2->B openai"] = {"compared_lines": [mask(x) for x in compared(r3)]}
    # R4: unchanged again -> no note (R3 -> R4)
    res, r4 = docs("14", "n23-R4-same-as-R3", s.A2.url, [X("paddle-ocr-vl", s.B.url, "openai", reading_format="spotting")])
    R["R4 same as R3"] = {"compared_lines": [mask(x) for x in compared(r4)]}
    # summary.json carries no note / URL; check_summary passes
    from evals.report import check_summary
    sm = json.loads((r3 / "summary.json").read_text())
    txt = json.dumps(sm)
    R["summary_R3"] = {"check_summary": (lambda: (check_summary(sm), "PASS")[1])() if True else None, "has_url_or_servers_text": any(w in txt for w in ("127.0.0.1", "Servers changed", "openai", "lmstudio")),
                       "reading_format_labels": sorted({v.get("reading_format") for v in (sm.get("candidates") or {}).values()} if isinstance(sm.get("candidates"), dict) else [])}
    # mixed M + L: the reload sentence and the temperature line
    res, r5 = docs("15", "n23-mixed-M-L", s.A.url, [{"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting",
                                                      "temperature": 0, "vision_thinking": False, "reasoning": "synthetic-reasoner"},
                                                     {"name": "L", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}])
    rep = (r5 / "report.md").read_text()
    sections = re.split(r"(?m)^## ", rep)
    def sec(name):
        for x in sections:
            if x.splitlines() and x.splitlines()[0].strip() == name: return x
        return ""
    R["mixed M/L report"] = {"M_reload_sentence": [mask(l) for l in sec("M").splitlines() if "reload" in l], "L_reload_sentence": [l for l in sec("L").splitlines() if "reload" in l],
                             "whole_report_reload_lines": len([l for l in rep.splitlines() if "reload" in l]),
                             "M_temperature_line": [mask(l) for l in sec("M").splitlines() if "emperature" in l], "L_temperature_line": [l for l in sec("L").splitlines() if "emperature" in l]}
    # reasoning replay against this mixed run later; run id kept
    json.dump({"mixed_run": r5.name}, open(h.WORK / "mixed23-run.json", "w"))
    # R5: task run twice with a server change -> note on the "compared with" lines
    out = h.WORK / "n23-tasks"; shutil.rmtree(out, ignore_errors=True)
    for k, cands, base in ((1, [X("synthetic-vision")], s.A.url), (2, [X("paddle-ocr-vl", s.B.url, "openai", reading_format="spotting")], s.A.url)):
        cfg = h.write_config(h.WORK / f"n23-t{k}.toml", base, *cands, sampling="temperature = 0.1")
        h.script(s.A, by_schema={"document_transcription": task_replies() * 2}); h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 10)
        args = ["--config", cfg, "--tasks", "transcription,receipt_layout", "--limit", "1", "--out", out]
        res = h.cli("evals.tasks", *args); h.record(f"07-1{6 + k}", f"n23-tasks-{k}", mask, ["evals.tasks", *args], res)
    tf = newest(out)
    R["task report compared-with lines"] = [mask(l) for l in (tf / "report.md").read_text().splitlines() if "ompared with" in l]
    # dry runs: mixed config, today's config, --compare-schema
    mixed = h.write_config(h.WORK / "dry-mixed.toml", s.A.url,
        {"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "vision_thinking": False, "reading_format": "spotting", "temperature": 0, "reasoning": "synthetic-reasoner"},
        {"name": "T", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting", "temperature": 0.1, "reasoning": "synthetic-reasoner"},
        {"name": "L", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}, sampling="temperature = 0.1")
    before = h.tree(C23); mark = s.order.mark()
    for k, (name, mod, args) in enumerate((("dry-documents-mixed", "evals.run", ["--corpus", C23, "--config", mixed, "--dry-run"]),
                                           ("dry-documents-mixed-compare-schema", "evals.run", ["--corpus", C23, "--config", mixed, "--dry-run", "--compare-schema"]),
                                           ("dry-tasks-mixed", "evals.tasks", ["--config", mixed, "--tasks", "transcription,receipt_layout", "--dry-run", "--out", h.WORK / "dry-out"]),
                                           ("dry-tasks-mixed-formats", "evals.tasks", ["--config", mixed, "--tasks", "transcription,receipt_layout", "--dry-run", "--formats", "v7-lines,spans", "--out", h.WORK / "dry-out"])), 20):
        res = h.cli(mod, *args); h.record(f"07-{k}", name, mask, [mod, *args], res)
        R[name] = {"exit": res[0], "stdout": [mask(x) for x in res[1].splitlines()]}
    R["dry_runs_wrote_nothing"] = {"corpus_unchanged": h.tree(C23) == before, "out_dir_exists": (h.WORK / "dry-out").exists(), "POSTs": [e[3] for e in s.order.since(mark) if e[2] == "POST"]}
h.write_json("07", "report-notes-and-dry-runs", R, mask)
print(json.dumps(R, indent=1)[:12000])
