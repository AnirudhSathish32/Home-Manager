"""SC-05 / SC-24 through the CLIs: LM Studio that cannot be emptied -> load_fail; base_url closed / without the native API; two LM Studio servers emptied."""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.tasks import TASKS
from model_server import vision_answer

ids = h.sub_ids()  # c1, c2: photo receipts
res_all = {}
counter = [0]

def photo(): return [fx.vision_reply(c) for c in ids]
def task_replies():
    t = TASKS["transcription"].cases()[0]; l = TASKS["receipt_layout"].cases()[0]; rows = l["expected"]["rows"]
    return [vision_answer(t["expected"]["text"].split("\n")), vision_answer([" ".join(c["text"] for c in r["cells"]) for r in rows], [r["indent"] for r in rows])]

def M(s, reasoning_url=None, **kw):
    d = {"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting", "reasoning": "synthetic-reasoner"}
    if reasoning_url: d["reasoning_url"] = reasoning_url
    return {**d, **kw}

def lines_of(folder): return [json.loads(t) for t in (Path(folder) / "results.jsonl").read_text().splitlines()]

def run_docs(label, s, mask, cfg_cands, base_url=None, repeat=1, tasks=False, setup=None, labels_loaded=("A",)):
    counter[0] += 1
    num = f"04-{counter[0]:02d}"
    cfg = h.write_config(h.WORK / f"lf-{counter[0]}.toml", base_url or s.A.url, *cfg_cands, sampling="temperature = 0.1")
    h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 40)
    h.script(s.A, by_schema={"document_transcription": (task_replies() if tasks else photo()) * 4})
    if setup: setup()
    mark = s.order.mark()
    if tasks:
        out = h.WORK / "lf-tasks-out"
        if out.exists(): shutil.rmtree(out)
        args = ["--config", cfg, "--tasks", "transcription,receipt_layout", "--limit", "1", "--out", out, "--repeat", repeat]
        res = h.cli("evals.tasks", *args); root = out
    else:
        args = ["--corpus", h.CORPUS, "--config", cfg, *h.case_args(ids), "--repeat", repeat]
        res = h.cli("evals.run", *args); root = h.CORPUS / "results"
    h.record(num, label, mask, ["evals.tasks" if tasks else "evals.run", *args], res)
    folder = h.newest_run(root)
    ls = lines_of(folder) if folder else []
    info = {"exit": res[0], "statuses": [(l["case_id"][:6] if "case_id" in l else l.get("task"), l["status"]) for l in ls],
            "B_chats": len(s.order.posts(mark, "B")), "A_chats": len(s.order.posts(mark, "A")),
            "B_paths": sorted({(e[2], e[3]) for e in s.order.since(mark, "B")}),
            "errors": sorted({(l.get("details", {}) or {}).get("error", l.get("error", ""))[:300] for l in ls if l["status"] == "load_fail"}),
            "failure_field": sorted({(l.get("details") or {}).get("failure", l.get("failure")) for l in ls}),
            "finished": bool(folder and json.load(open(folder / "run.json")).get("finished_at"))}
    info["error_len_max"] = max([len(e) for e in info["errors"]] or [0])
    info["errors"] = [mask(e) for e in info["errors"]]
    sm = folder / "summary.json" if folder else None
    if sm and sm.exists():
        text = sm.read_text(); info["summary_mentions_load_fail"] = "load_fail" in text
    if folder:
        info["case_ids_in_error"] = any(c in e for c in ids for e in info["errors"])
    res_all[f"{num} {label}"] = info
    if folder and not tasks: pass
    return folder, mark

with esf.servers(("A", "B", "A2", "N"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    # a. unload refused once: only the first case
    run_docs("documents-unload-500-once", s, mask, [M(s)], setup=lambda: s.A.fail(unload_status=500, once=True))
    # b. unload always refused, repeat 2
    run_docs("documents-unload-500-always-repeat2", s, mask, [M(s)], repeat=2, setup=lambda: s.A.fail(unload_status=500, once=False))
    s.A.knob.clear()
    # c. native listing answers 500 always
    run_docs("documents-listing-500-always", s, mask, [M(s)], setup=lambda: s.A.fail(listing_status=500, once=False))
    s.A.knob.clear()
    # e. [server] base_url on a closed port that no role uses (reasoning on A2)
    run_docs("documents-base-url-closed-port", s, mask, [M(s, reasoning_url=s.A2.url)], base_url=s.closed)
    # f. [server] base_url without the native API (N), reasoning on A2
    run_docs("documents-base-url-no-native-api", s, mask, [M(s, reasoning_url=s.A2.url)], base_url=s.N.url)
    # g. task suite, unload always 500
    run_docs("tasks-unload-500-always", s, mask, [M(s)], tasks=True, setup=lambda: s.A.fail(unload_status=500, once=False))
    s.A.knob.clear()
    # h. SC-24.1: base_url A (no role on it), reasoning on A2: both emptied before each B chat
    mark0 = s.order.mark()
    folder, mark = run_docs("documents-two-lmstudio-A-unused-A2-reasoning", s, mask, [M(s, reasoning_url=s.A2.url)])
    held = {}
    for lab in ("A", "A2"):
        init = esf.A_LOADED
        ok = []
        for e in s.order.posts(mark, "B"):
            hs = [x for x in esf.loaded_over_time(s.order, lab, init, upto=e[0]) if x[0] <= e[0]]
            ok.append((hs[-1][1] if hs else frozenset(init)) - {esf.EMBED} == frozenset())
        held[lab] = bool(ok) and all(ok)
    res_all["04-last SC-24.1 emptied A and A2 before every B chat"] = held
h.write_json("04", "load-fail-summary", res_all, mask)
for k, v in res_all.items():
    print(k, json.dumps(v)[:700])
