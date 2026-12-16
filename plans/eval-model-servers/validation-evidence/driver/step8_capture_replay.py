# NOTE: its SC-15 box check and SC-20 unload-500 variant were harness faults, redone in step8b_fix.py (see validation.md "How it was run").
"""SC-15/16 (spotting capture, boxes, parser replay), SC-20 (reasoning replay with reasoning on fake openai B, unload 500), SC-18 (summary holds no private strings)."""
import json, re, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.corpus import Corpus

C = h.WORK / "corpus23"
c1, c2, _ = esf.sub_cases(Corpus(C)); ids = [c1, c2]
def photo(): return [fx.vision_reply(c) for c in ids]
R = {}
def runs(root): return h.run_dirs(root)

with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    s.B.state["models"] = ["paddle-ocr-vl", "paddle-reasoner"]
    cfg = h.write_config(h.WORK / "cap.toml", s.A.url,
        {"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting", "vision_thinking": False, "temperature": 0, "reasoning": "synthetic-reasoner"},
        {"name": "L", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}, sampling="temperature = 0.1")
    h.script(s.A, by_schema={"document_transcription": photo()}); h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 10)
    args = ["--corpus", C, "--config", cfg, *h.case_args(ids), "--capture-stages"]
    res = h.cli("evals.run", *args); h.record("08-1", "capture-M-L", mask, ["evals.run", *args], res)
    base = h.newest_run(C / "results"); base_id = base.name
    # ---- SC-15: boxes of M's shared page from the spotting tokens, computed here from the contract's rule
    case_dir = base / "stages" / "v-%4D" / ids[0] / "0"
    page = json.loads((case_dir / "shared_page" / "page-1.json").read_text())
    sd = json.loads((case_dir / "stages.json").read_text())
    L_sd = json.loads((base / "stages" / "v-%4C" / ids[0] / "0" / "stages.json").read_text())
    prev_w, prev_h = L_sd["units"][0]["preprocessing"]["image_size"]   # the preview as v7-lines sent it (the saved preview's size)
    toks = {t: b for t, b in esf.TWO_ROWS}
    def box(corners):
        xs, ys = corners[0::2], corners[1::2]
        return [min(xs) * prev_w / 1000, min(ys) * prev_h / 1000, max(xs) * prev_w / 1000, max(ys) * prev_h / 1000]
    found = []
    def walk(o):
        if isinstance(o, dict):
            if "text" in o and any(k in o for k in ("box", "bbox")): found.append(o)
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    walk(page)
    R["SC-15 page keys"] = sorted(page)[:12]
    R["SC-15 pieces"] = [(p["text"], p.get("box") or p.get("bbox")) for p in found][:6]
    exp = [(t, box(c)) for t, c in esf.TWO_ROWS]
    R["SC-15 preview"] = [prev_w, prev_h]
    if found:
        got = [(p["text"], p.get("box") or p.get("bbox")) for p in found]
        R["SC-15 within_1px_of_independent_calc"] = len(got) == len(exp) and all(g[0] == e[0] and all(abs(a - b) <= 1 for a, b in zip(g[1], e[1])) for g, e in zip(got, exp))
        R["SC-15 expected"] = [(t, [round(x, 2) for x in b]) for t, b in exp]
    R["SC-16 stages.json"] = {"versions": {k: sd["versions"][k] for k in ("reader", "parser")}, "stages_ran": {k: v["status"] for k, v in sd["stages"].items()},
                              "reader_artifact": [u["file"] for u in sd["stages"]["reader"]["units"]], "shared_page_positions": page.get("positions") if isinstance(page, dict) else None}
    # ---- SC-16: parser replay of the capture
    mark = s.order.mark()
    args = ["--corpus", C, "--run", base_id, "--stage", "parser"]
    res = h.cli("evals.replay", *args); h.record("08-2", "replay-parser", mask, ["evals.replay", *args], res)
    rp = h.newest_run(C / "results")
    rpj = json.loads((rp / "run.json").read_text())
    cap_page = (case_dir / "shared_page" / "page-1.json").read_bytes()
    # replayed spotting case: find the same case folder
    rcase = [p for p in (rp / "stages").rglob("stages.json") if p.parent.parent.name == ids[0] and "%4D" in str(p)]
    rpage_p = rcase[0].parent / "shared_page" / "page-1.json" if rcase else None
    rpage = rpage_p.read_bytes() if rpage_p and rpage_p.exists() else None
    R["SC-16 replay"] = {"exit": res[0], "replay_of": rpj.get("replay_of"), "is_baseline": rpj.get("replay_of") == base_id, "stage": rpj.get("stage"),
                         "requests_to_servers": len(s.order.posts(mark)), "page_files_equal": rpage == cap_page if rpage else "page not recomputed (a reference)", "stdout_tail": mask(res[1]).splitlines()[-12:],
                         "versions_in_run_json": rpj.get("stage_versions"), "report_mentions_handwriting": [l for l in (rp / "report.md").read_text().splitlines() if "andwrit" in l][:4]}
    # ---- SC-20: reasoning replay with reasoning on openai B
    rcfg = h.write_config(h.WORK / "replay-reason.toml", s.A.url, {"name": "rb", "reasoning": "paddle-reasoner", "reasoning_url": s.B.url, "reasoning_provider": "openai", "reasoning_thinking": False,
                                                                       "temperature": 0}, sampling="temperature = 0.1")
    mark = s.order.mark()
    args = ["--corpus", C, "--run", base_id, "--stage", "reasoning", "--config", rcfg]
    res = h.cli("evals.replay", *args); h.record("08-3", "replay-reasoning-on-B", mask, ["evals.replay", *args], res)
    rr = h.newest_run(C / "results"); rj = json.loads((rr / "run.json").read_text())
    ok = []
    for e in s.order.posts(mark, "B"):
        hs = [x for x in esf.loaded_over_time(s.order, "A", esf.A_LOADED, upto=e[0]) if x[0] <= e[0]]
        ok.append((hs[-1][1] if hs else frozenset(esf.A_LOADED)) - {esf.EMBED} == frozenset())
    bodies = [json.loads(e[4]) for e in s.order.posts(mark, "B")]
    R["SC-20 replay"] = {"exit": res[0], "B_chats": len(bodies), "A_chats": len(s.order.posts(mark, "A")), "A_empty_before_each_B_chat": bool(ok) and all(ok),
                         "B_only_allowed": {(e[2], e[3]) for e in s.order.since(mark, "B")} <= {("POST", "/v1/chat/completions"), ("GET", "/v1/models"), ("GET", "/api/v1/models")},
                         "B_bodies_ctk_false_temp0": all(b.get("chat_template_kwargs") == {"enable_thinking": False} and b["temperature"] == 0 for b in bodies),
                         "any_image": any(h.has_image(b) for b in bodies),
                         "run_json_roles": [c.get("roles") for c in rj["candidates"]], "run_json_identity": [{k: v for k, v in (c.get("identity") or {}).get("reasoning", {}).items() if k != "fingerprint"} for c in rj["candidates"]],
                         "run_json_sampling": [c.get("sampling") for c in rj["candidates"]],
                         "report_reload_sentence": [l for l in (rr / "report.md").read_text().splitlines() if "reload" in l],
                         "report_no_model_ranked": [l for l in (rr / "report.md").read_text().splitlines() if "ranked" in l][:3]}
    # unload 500 in the replay
    s.A.fail(unload_status=500, once=False); mark = s.order.mark()
    args = ["--corpus", C, "--run", base_id, "--stage", "reasoning", "--config", rcfg]
    res = h.cli("evals.replay", *args); h.record("08-4", "replay-reasoning-unload-500", mask, ["evals.replay", *args], res)
    s.A.knob.clear()
    rr2 = h.newest_run(C / "results")
    sm = json.loads((rr2 / "summary.json").read_text()) if (rr2 / "summary.json").exists() else {}
    R["SC-20 unload-500"] = {"exit": res[0], "B_chats": len(s.order.posts(mark, "B")), "stdout_tail": mask(res[1]).splitlines()[-6:],
                             "load_fail_in_stage_measures_or_report": "load_fail" in (rr2 / "report.md").read_text() or "load_fail" in json.dumps(sm)}
h.write_json("08", "capture-replay", R, mask)
print(json.dumps(R, indent=1, default=str)[:9000])
