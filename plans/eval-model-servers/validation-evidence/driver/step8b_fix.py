"""Step 8 correction (my harness): SC-15 applies the page's own `to_preview` (boxes are in the sent image's pixels, `coordinate_system: image_pixels`) before comparing with
token/1000 x preview size; SC-20's unload-500 variant needs a generative model loaded on A first (the previous replay had left A empty, so there was nothing to unload)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf = h.esf
from evals.corpus import Corpus
C = h.WORK / "corpus23"
c1, c2, _ = esf.sub_cases(Corpus(C)); ids = [c1, c2]
base = sorted(p for p in (C / "results").iterdir() if (p / "stages").exists() and (p / "stages" / "v-%4D").exists() and not (json.loads((p / "run.json").read_text()).get("replay_of")))[-1]
R = {"baseline_is_capture": base.name != ""}
# ---- SC-15
for cid in ids:
    d = base / "stages" / "v-%4D" / cid / "0"
    pg = json.loads((d / "shared_page" / "page-1.json").read_text())["positioned"]
    prev = json.loads((base / "stages" / "v-%4C" / cid / "0" / "stages.json").read_text())["units"][0]["preprocessing"]["image_size"]
    sx, _, _, sy, _, _ = pg["to_preview"]
    errs = []
    for (text, corners), piece in zip(esf.TWO_ROWS, pg["pieces"]):
        xs, ys = corners[0::2], corners[1::2]
        want = [min(xs) * prev[0] / 1000, min(ys) * prev[1] / 1000, max(xs) * prev[0] / 1000, max(ys) * prev[1] / 1000]
        b = piece["box"]; got = [b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy]
        errs.append(max(abs(a - c) for a, c in zip(got, want)))
        assert piece["text"] == text
    R[f"SC-15 {cid[:6]}"] = {"preview": prev, "to_preview": pg["to_preview"], "max_error_px": round(max(errs), 4), "within_1px": max(errs) <= 1, "coordinate_system": pg["coordinate_system"],
                              "pieces": len(pg["pieces"]), "rows": [l["text"] for l in pg["layout_lines"]]}
# ---- SC-20 unload 500, with A holding the reasoner
with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    s.B.state["models"] = ["paddle-ocr-vl", "paddle-reasoner"]
    rcfg = h.write_config(h.WORK / "replay-reason2.toml", s.A.url, {"name": "rb", "reasoning": "paddle-reasoner", "reasoning_url": s.B.url, "reasoning_provider": "openai", "reasoning_thinking": False,
                                                                     "temperature": 0}, sampling="temperature = 0.1")
    s.A.fail(unload_status=500, once=False); mark = s.order.mark()
    args = ["--corpus", C, "--run", base.name, "--stage", "reasoning", "--config", rcfg]
    res = h.cli("evals.replay", *args); h.record("08-5", "replay-reasoning-unload-500", mask, ["evals.replay", *args], res)
    rr = h.newest_run(C / "results"); lines = [json.loads(t) for t in (rr / "results.jsonl").read_text().splitlines()] if (rr / "results.jsonl").exists() else []
    R["SC-20 unload-500"] = {"exit": res[0], "stdout_tail": mask(res[1]).splitlines()[-8:], "B_chats": len(s.order.posts(mark, "B")), "A_chats": len(s.order.posts(mark, "A")),
        "A_unload_attempts": len([e for e in s.order.since(mark, "A") if e[3] == "/api/v1/models/unload"]),
        "statuses": sorted({(l.get("status"), (l.get("details") or {}).get("failure", l.get("failure"))) for l in lines}),
        "errors": sorted({mask(str((l.get("details") or {}).get("error", l.get("error")))[:300]) for l in lines}), "finished": bool(json.loads((rr / "run.json").read_text()).get("finished_at"))}
h.write_json("08b", "boxes-and-replay-unload-500", R, mask)
print(json.dumps(R, indent=1, default=str))
