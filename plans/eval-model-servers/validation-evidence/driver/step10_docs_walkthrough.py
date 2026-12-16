"""Item 6: follow docs/evals.md "Model servers" as a user would. The doc's example config is extracted from the doc itself; fake LM Studio listens on 1234 and fake llama-server on 8081
(the ports the doc's config names), so the doc's own commands run verbatim, from a scratch working directory with PYTHONPATH on the repo. Nothing in the repo is written."""
import json, os, re, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from model_server import vision_answer, spans_answer

R = {}
doc = (h.REPO / "docs/evals.md").read_text()
sec = doc[doc.index("### Model servers"):doc.index("## The two table readers")]
blocks = re.findall(r"```toml\n(.*?)```", sec, re.S)
cmds = re.findall(r"```powershell\n(.*?)```", sec, re.S)
R["doc_blocks"] = {"toml": len(blocks), "powershell": len(cmds)}
cwd = h.WORK / "docs-cwd"; shutil.rmtree(cwd, ignore_errors=True); cwd.mkdir()
(cwd / "my-models.toml").write_text(blocks[0])
env = dict(os.environ, PYTHONPATH=f"{h.REPO}:{h.REPO}/src")
def run(cmdline, mask, name):
    argv = cmdline.split()
    assert argv[0] == "python"
    p = subprocess.run([h.PY, *argv[1:]], cwd=cwd, env=env, capture_output=True, text=True, timeout=1800)
    h.record(name[:5], name[6:], mask, argv[1:], (p.returncode, p.stdout, p.stderr))
    return p
order = esf.Order()
A = esf.start_labelled("A", order, 1234, True, esf.A_MODELS, None)
B = esf.start_labelled("B", order, 8081, False, esf.B_MODELS, esf.B_META, owned_by="llamacpp")
try:
    mask = h.Mask([A, B]); mask.add(1234, "A=LM Studio:1234"); mask.add(8081, "B=llama-server:8081")
    llama_cmd = [l for l in cmds[0].splitlines() if l.startswith("llama-server")][0]
    R["llama_server_command_in_doc"] = llama_cmd
    lines = [l.strip() for l in cmds[1].splitlines() if l.strip().startswith("python")]
    R["order_commands_in_doc"] = lines
    # 1. the three commands as printed, in order (dry runs; the doc says each --dry-run "checks the servers and models and prints what would run")
    mark = order.mark()
    outs = []
    for i, l in enumerate(lines, 1):
        p = run(l, mask, f"10-{i}-doc-command-{i}")
        outs.append({"cmd": l, "exit": p.returncode, "stdout": [mask(x) for x in p.stdout.splitlines()][:12], "stderr_tail": [mask(x) for x in p.stderr.splitlines()][-3:]})
    R["doc_commands_dry"] = outs
    R["POSTs_during_dry_runs"] = [e[3] for e in order.since(mark) if e[2] == "POST"]
    # 2. step 1 for real ("Drop --dry-run to run it"): receipt_layout over baseline, paddle-spotting, paddle (@v7-lines, @spans)
    from evals.tasks import TASKS
    layout = TASKS["receipt_layout"].cases()
    def v7(c): return vision_answer([" ".join(x["text"] for x in r["cells"]) for r in c["expected"]["rows"]], [r["indent"] for r in c["expected"]["rows"]])
    spans = spans_answer([("Bottled Water 2.50", [10, 10, 990, 30])])
    for st, labelled in ((A, "A"), (B, "B")):
        st.state["requests"].clear()
    A.state.update(by_schema={"document_transcription": [v7(c) for c in layout], "document_text_spans": [spans] * len(layout)})
    B.state.update(raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * len(layout), output=v7(layout[0]), by_schema={"document_text_spans": [spans] * len(layout)})
    real = lines[0].replace(" --dry-run", "")
    p = run(real, mask, "10-4-doc-step1-real-run")
    out_dir = None
    # evals.tasks writes under its default out dir (DEFAULT_OUT); find the newest folder
    R["step1_real"] = {"exit": p.returncode, "stdout_head": [mask(x) for x in p.stdout.splitlines()[:4]], "stdout_tail": [mask(x) for x in p.stdout.splitlines()[-3:]]}
    m = re.search(r"Report: (\S+)report\.md", p.stdout)
    if m:
        folder = Path(m.group(1))
        run_json = json.loads((folder / "run.json").read_text())
        R["step1_real"]["variants"] = [c["name"] for c in run_json["candidates"]]
        R["step1_real"]["paddle_spotting_requests_spotting"] = None
        rep = (folder / "report.md").read_text()
        R["step1_real"]["report_decision"] = [l for l in rep.splitlines() if "no model is ranked" in l or "Compared" in l][:3]
        R["step1_real"]["report_has_usable_boxes_column"] = "Usable boxes" in rep and "Median overlap" in rep
        R["step1_real"]["task_out_in_repo"] = str(folder).startswith(str(h.REPO))
        R["step1_real"]["folder"] = mask(str(folder))
    # 3. step 2 for real: the synthetic documents suite end to end
    for st in (A, B): st.state["requests"].clear()
    A.state.pop("by_schema", None); A.state.pop("raw_outputs", None)
    mark = order.mark()
    B.state.update(raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 400, by_schema={}, output=vision_answer(["Bottled Water 2.50", "Total 2.50"]))
    A.state.update(output=vision_answer(["Bottled Water 2.50", "Total 2.50"]))
    real2 = lines[2].replace(" --dry-run", "")
    p = run(real2, mask, "10-5-doc-step2-real-run")
    R["step2_real"] = {"exit": p.returncode, "stdout_tail": [mask(x) for x in p.stdout.splitlines()[-5:]], "stderr_tail": [mask(x) for x in p.stderr.splitlines()[-3:]]}
    res = cwd / "synthetic" / "results"
    folder = h.newest_run(res)
    if folder:
        rj = json.loads((folder / "run.json").read_text())
        R["step2_real"]["candidates"] = [(c["name"], c.get("reading_format"), c["roles"]["vision"]["provider"]) for c in rj["candidates"]]
        ls = [json.loads(t) for t in (folder / "results.jsonl").read_text().splitlines()]
        from collections import Counter
        R["step2_real"]["status_by_candidate"] = {c: dict(Counter(l["status"] for l in ls if l["candidate"] == c)) for c in {l["candidate"] for l in ls}}
        R["step2_real"]["B_paths"] = sorted({(e[2], e[3]) for e in order.since(mark, "B")})
        rep = (folder / "report.md").read_text()
        R["step2_real"]["reload_sentences"] = [mask(l) for l in rep.splitlines() if "reload" in l]
    R["gaps"] = {}
finally:
    A.stop(); B.stop()
h.write_json("10", "docs-walkthrough", R, mask)
print(json.dumps(R, indent=1, default=str)[:7000])
