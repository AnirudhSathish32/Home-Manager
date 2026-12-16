"""SC-16.2/.3/.6 (reader artifact = raw reply bytes; later-stage replays of a spotting capture), SC-18 (summary.json holds the label `spotting` and none of the seeded private strings)."""
import json, re, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.corpus import Corpus
R = {}
C = h.WORK / "corpus23"
c1, c2, _ = esf.sub_cases(Corpus(C)); ids = [c1, c2]
base = sorted(p for p in (C / "results").iterdir() if (p / "stages" / "v-%4D").exists() and not json.loads((p / "run.json").read_text()).get("replay_of"))[-1]
raw = esf.spotting_answer(esf.TWO_ROWS)
reader = (base / "stages" / "v-%4D" / ids[0] / "0" / "reader" / "page-1-main.txt").read_bytes()
R["SC-16.2 reader artifact == raw reply (tokens included)"] = reader == raw.encode() or reader.decode() == raw
R["SC-16.2 artifact contains LOC tokens"] = reader.decode().count("<|LOC_") 
with esf.servers(("A", "B")) as s:
    mask = h.Mask(s)
    for k, stage in enumerate(("shared_page", "engine", "handoff"), 1):
        mark = s.order.mark()
        args = ["--corpus", C, "--run", base.name, "--stage", stage]
        res = h.cli("evals.replay", *args); h.record(f"09-{k}", f"replay-{stage}-of-spotting-capture", mask, ["evals.replay", *args], res)
        rp = h.newest_run(C / "results")
        sd = [json.loads(p.read_text()) for p in (rp / "stages").rglob("stages.json") if "%4D" in str(p) and p.parent.parent.name == ids[0]]
        eng = sd[0]["stages"]["engine"] if sd else None
        R[f"SC-16.6 replay {stage}"] = {"exit": res[0], "requests": len(s.order.posts(mark)), "M_versions": sd[0]["versions"] if sd else None,
                                         "M_engine_stage": ({"status": eng["status"], "reason": eng.get("reason"), "units": [(u["status"], u.get("reason"), u.get("from")) for u in eng["units"]]} if eng else None)}
# ---- SC-18
P = h.WORK / "corpus-PRIVATE-PATH-7"
shutil.rmtree(P, ignore_errors=True)
subprocess.run([h.PY, "-m", "evals.synthetic", str(P)], cwd=h.REPO, check=True, capture_output=True)
pc1, pc2, _ = esf.sub_cases(Corpus(P))
MARK = "PRIVATE"
with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    s.B.state["models"] = ["paddle-ocr-vl/../PRIVATE-B-model-1"]
    pieces = [(f"PRIVATE-{pc1[:4]}-{i}", box) for i, (_, box) in enumerate(esf.TWO_ROWS, 1)]
    cfg = h.write_config(h.WORK / "priv.toml", s.A.url, {"name": "M", "vision": "paddle-ocr-vl/../PRIVATE-B-model-1", "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting", "reasoning": "synthetic-reasoner"})
    h.script(s.A); h.script(s.B, raw_outputs=[esf.spotting_answer(pieces)] * 6)
    args = ["--corpus", P, "--config", cfg, "--case", pc1, "--case", pc2, "--capture-stages"]
    res = h.cli("evals.run", *args); h.record("09-4", "private-seeded-run", mask, ["evals.run", *args], res)
    folder = h.newest_run(P / "results")
    summary = (folder / "summary.json").read_text()
    sm = json.loads(summary)
    R["SC-18"] = {"exit": res[0], "private_in_summary": MARK in summary, "private_in_run_json": MARK in (folder / "run.json").read_text(), "private_in_terminal": MARK in res[1] + res[2],
                  "private_in_report": MARK in (folder / "report.md").read_text(),
                  "private_in_stage_artifacts(expected, private by design)": sum(MARK in p.read_text(errors="ignore") for p in (folder / "stages").rglob("*") if p.is_file()),
                  "private_in_stages_json": any(MARK in p.read_text() for p in (folder / "stages").rglob("stages.json")),
                  "corpus_path_in_summary": "PRIVATE-PATH" in summary or str(P) in summary,
                  "summary_labels": sorted({str(v) for v in re.findall(r'"reading_format": "([^"]+)"', summary)}),
                  "unlabelled_in_summary": summary.count("unlabelled")}
    sub = subprocess.run([h.PY, "-c", "import sys,json;from pathlib import Path;from evals.report import rebuild,check_summary;from evals.corpus import Corpus;"
                          "f=Path(sys.argv[2]);rebuild(Corpus(sys.argv[1]),f);check_summary(json.loads((f/'summary.json').read_text()));print('PASS')", str(P), str(folder)], cwd=h.REPO, capture_output=True, text=True)
    R["SC-18 rebuild + check_summary"] = {"stdout": sub.stdout.strip(), "stderr_tail": sub.stderr.strip().splitlines()[-2:], "private_in_summary_after_rebuild": MARK in (folder / "summary.json").read_text()}
h.write_json("09", "later-stages-and-privacy", R, mask)
print(json.dumps(R, indent=1, default=str))
