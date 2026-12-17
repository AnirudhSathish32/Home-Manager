"""Item 2 control: a config with no new keys (candidate L only) run by the pre-feature code (git archive b13610d) and by HEAD on identical fakes, documents and task suite:
request sequences and bodies, result lines, summary.json and report.md are equal; run.json differs only by roles and sampling in each candidate."""
import json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.tasks import TASKS
from model_server import vision_answer

def task_replies():
    t = TASKS["transcription"].cases()[0]; l = TASKS["receipt_layout"].cases()[0]; rows = l["expected"]["rows"]
    return [vision_answer(t["expected"]["text"].split("\n")), vision_answer([" ".join(c["text"] for c in r["cells"]) for r in rows], [r["indent"] for r in rows])]

ids = h.sub_ids(with_pdf=True)
SECONDS_KEYS = re.compile(r"(wall_seconds|latency|_ms$|_seconds)")

def strip(v):
    if isinstance(v, dict):
        return {k: strip(x) for k, x in v.items() if k not in ("run_id", "started_at", "finished_at", "git") and not SECONDS_KEYS.search(k)}
    if isinstance(v, list):
        return [strip(x) for x in v]
    return v

def one(pre):
    tag = "pre" if pre else "now"
    docs_root = h.WORK / f"asis-{tag}"
    import shutil
    # a private copy of the 3-case corpus (results/ would otherwise accumulate)
    if docs_root.exists(): shutil.rmtree(docs_root)
    with esf.servers(("A",)) as s:
        mask = h.Mask(s)
        cfg = h.write_config(h.WORK / f"asis-{tag}.toml", s.A.url, {"name": "L", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}, sampling="temperature = 0.1")
        h.script(s.A, by_schema={"document_transcription": [fx.vision_reply(c) for c in ids[:2]]})
        res = h.cli("evals.run", "--corpus", h.CORPUS, "--config", cfg, *h.case_args(ids), "--capture-stages", pre=pre)
        h.record(f"02-3{'a' if pre else 'b'}", f"as-today-documents-{tag}", mask, ["evals.run", "--corpus", "<corpus>", "--config", cfg.name, "<3 cases>", "--capture-stages"], res)
        folder = h.newest_run(h.CORPUS / "results")
        kept = docs_root; shutil.copytree(folder, kept)
        shutil.rmtree(folder)
        docs_order = [(e[2], e[3], e[4].decode()) for e in s.order.since(0)]
        mark = s.order.mark()
        h.script(s.A, by_schema={"document_transcription": task_replies()})
        out = h.WORK / f"asis-tasks-{tag}"
        if out.exists(): shutil.rmtree(out)
        res2 = h.cli("evals.tasks", "--config", cfg, "--tasks", "transcription,receipt_layout", "--limit", "1", "--out", out, pre=pre)
        h.record(f"02-3{'c' if pre else 'd'}", f"as-today-tasks-{tag}", mask, ["evals.tasks", "--config", cfg.name, "--tasks", "transcription,receipt_layout", "--limit", "1"], res2)
        task_folder = h.newest_run(out)
        task_order = [(e[2], e[3], e[4].decode()) for e in s.order.since(mark)]
        m = mask
        return {"mask": m, "docs": kept, "docs_order": [(a, b, m(c)) for a, b, c in docs_order], "tasks": task_folder, "task_order": [(a, b, m(c)) for a, b, c in task_order],
                "exit": (res[0], res2[0])}

pre, now = one(True), one(False)
def jl(p): return [json.loads(t) for t in (Path(p) / "results.jsonl").read_text().splitlines()]
def rj(p): return json.loads((Path(p) / "run.json").read_text())
out = {"exit_codes": {"pre": pre["exit"], "now": now["exit"]}}
for suite, key, order_key in (("documents", "docs", "docs_order"), ("tasks", "tasks", "task_order")):
    P, N = pre[key], now[key]
    out[suite] = {
        "request_sequence_and_bodies_equal": pre[order_key] == now[order_key], "n_requests": len(now[order_key]),
        "result_lines_equal_stripped": [strip(l) for l in jl(P)] == [strip(l) for l in jl(N)],
        "summary_equal": (strip(json.loads((Path(P) / "summary.json").read_text())) == strip(json.loads((Path(N) / "summary.json").read_text()))) if (Path(P) / "summary.json").exists() else "n/a",
    }
    rp, rn = rj(P), rj(N)
    def delta(a, b, path=""):
        d = []
        for k in sorted(set(a) | set(b)):
            if k in ("run_id", "started_at", "finished_at", "git"): continue
            if k not in a: d.append(f"+{path}{k}")
            elif k not in b: d.append(f"-{path}{k}")
            elif isinstance(a[k], dict) and isinstance(b[k], dict): d += delta(a[k], b[k], path + k + ".")
            elif a[k] != b[k] and not (isinstance(a[k], str) and re.search(r"127\.0\.0\.1", str(a[k])) ) and k != "fingerprint": d.append(f"~{path}{k}")
        return d
    top = delta({k: v for k, v in rp.items() if k != "candidates"}, {k: v for k, v in rn.items() if k != "candidates"})
    cand = [delta(a, b) for a, b in zip(rp["candidates"], rn["candidates"])]
    out[suite]["run_json_top_level_delta"] = top
    out[suite]["run_json_candidate_delta"] = cand
    rep_p = (Path(P) / "report.md").read_text(); rep_n = (Path(N) / "report.md").read_text()
    norm = lambda t: re.sub(r"\d+(\.\d+)?\s?(s|ms)\b", "<t>", re.sub(r"\d{8}T\d{12}Z-[0-9a-f]{6}", "<run>", re.sub(r"\d{4}-\d\d-\d\d[T ][\d:.]+Z?", "<time>", re.sub(r"127\.0\.0\.1:\d+", "<A>", t))))
    out[suite]["report_md_equal_masked"] = norm(rep_p) == norm(rep_n)
h.write_json("02-3", "as-today-comparison", out)
print(json.dumps(out, indent=1))

# --- where do the task request sequences differ?
for i, (a, b) in enumerate(zip(pre["task_order"], now["task_order"])):
    if a != b:
        print("first difference at", i); print("pre:", a[0], a[1], a[2][:300]); print("now:", b[0], b[1], b[2][:300]); break
print(len(pre["task_order"]), len(now["task_order"]))
print([(a, b) for a, b, _ in pre["task_order"]])
print([(a, b) for a, b, _ in now["task_order"]])
