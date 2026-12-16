"""SC-04-V2/V5/V6, SC-13 (spotting reply failures through the documents run), SC-07 judge (task run), via the real CLIs."""
import json, shutil, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.tasks import TASKS
from model_server import vision_answer

ids = h.sub_ids()
R = {}
cnt = [0]
def photo(): return [fx.vision_reply(c) for c in ids]
def task_replies():
    t = TASKS["transcription"].cases()[0]; l = TASKS["receipt_layout"].cases()[0]; rows = l["expected"]["rows"]
    return [vision_answer(t["expected"]["text"].split("\n")), vision_answer([" ".join(c["text"] for c in r["cells"]) for r in rows], [r["indent"] for r in rows])]
def lines_of(folder): return [json.loads(t) for t in (Path(folder) / "results.jsonl").read_text().splitlines()]
def M(s, **kw): return {"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting", "reasoning": "synthetic-reasoner", **kw}

def docs(label, s, mask, cands, extra=(), args_cases=ids):
    cnt[0] += 1; num = f"05-{cnt[0]:02d}"
    cfg = h.write_config(h.WORK / f"var-{cnt[0]}.toml", s.A.url, *cands, sampling="temperature = 0.1")
    mark = s.order.mark()
    args = ["--corpus", h.CORPUS, "--config", cfg, *h.case_args(args_cases), *extra]
    res = h.cli("evals.run", *args)
    h.record(num, label, mask, ["evals.run", *args], res)
    return num, res, h.newest_run(h.CORPUS / "results"), mark

with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    # --- SC-04-V2 reverse mix: vision on A (lmstudio), reasoning on B (openai)
    h.script(s.A, by_schema={"document_transcription": photo()})
    h.script(s.B)  # reasoning on B: the default (v7 shaped) reply is rejected by extraction; chat traffic is what matters
    num, res, folder, mark = docs("reverse-mix-reasoning-on-B", s, mask,
        [{"name": "Rv", "vision": "synthetic-vision", "reasoning": "paddle-ocr-vl", "reasoning_url": s.B.url, "reasoning_provider": "openai"}])
    ok = []
    for e in s.order.posts(mark, "B"):
        hs = [x for x in esf.loaded_over_time(s.order, "A", esf.A_LOADED, upto=e[0]) if x[0] <= e[0]]
        ok.append((hs[-1][1] if hs else frozenset(esf.A_LOADED)) - {esf.EMBED} == frozenset())
    seq = []
    for e in s.order.since(mark):
        if e[3] == "/v1/chat/completions": seq.append(f"{e[1]}:chat" + (":img" if h.has_image(json.loads(e[4])) else ""))
        elif e[3].startswith("/api/v1/models/") and e[3].endswith(("load", "unload")): seq.append(f"{e[1]}:{e[3].rsplit('/',1)[1]}")
    R["SC-04-V2"] = {"exit": res[0], "B_chats": len(s.order.posts(mark, "B")), "A_empty_at_each_B_chat": all(ok) and bool(ok), "first_case_sequence": seq[:14],
                     "B_only_allowed": {(e[2], e[3]) for e in s.order.since(mark, "B")} <= {("POST", "/v1/chat/completions"), ("GET", "/v1/models"), ("GET", "/api/v1/models")}}
    # --- SC-04-V6: B answers 422 (chat_template_kwargs rejected)
    h.script(s.A, by_schema={"document_transcription": photo()})
    h.script(s.B, status=422, error_body="chat_template_kwargs not supported")
    num, res, folder, mark = docs("thinking-rejected-422", s, mask, [M(s, vision_thinking=False)])
    ls = lines_of(folder)
    R["SC-04-V6"] = {"exit": res[0], "B_chats": len(s.order.posts(mark, "B")), "failures": sorted({(l["details"].get("failure"), l["status"]) for l in ls}),
                     "errors": sorted({str(l["details"].get("error"))[:140] for l in ls}), "B_bodies_all_carry_ctk": all("chat_template_kwargs" in json.loads(e[4]) for e in s.order.posts(mark, "B")),
                     "attempts": [l["details"].get("attempts") for l in ls][:1]}
    # --- SC-04-V5: B stops after the first case's vision call
    h.script(s.A, by_schema={"document_transcription": photo()})
    h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 10)
    stop = threading.Event()
    mark_v5 = s.order.mark()
    def watcher():
        while not stop.is_set():
            ents = s.order.since(mark_v5)
            bi = [i for i, e in enumerate(ents) if e[1] == "B" and e[3] == "/v1/chat/completions"]
            if bi and any(e[1] == "A" and e[3] == "/v1/chat/completions" for e in ents[bi[0]:]):
                s.B.stop(); return
            time.sleep(0.005)
    t = threading.Thread(target=watcher); t.start()
    num, res, folder, mark = docs("B-stops-after-case-1", s, mask, [M(s)])
    stop.set(); t.join()
    ls = lines_of(folder)
    R["SC-04-V5"] = {"exit": res[0], "lines": [(l["case_id"][:6], l["status"], l["details"].get("failure")) for l in ls], "finished": bool(json.load(open(folder / "run.json")).get("finished_at"))}
h.write_json("05", "variants-V2-V5-V6", R, mask)
print(json.dumps(R, indent=1, default=str)[:3500])
