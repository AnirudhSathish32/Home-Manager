"""Remaining CLI checks: SC-02.3/.4/.6/.7/.8 (accepted values, defaults, names, one URL one provider), SC-10 real --compare-schema run, FR-10 --known-good with an own format,
--vision-only, FR-18 replay dry run."""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.corpus import Corpus

C = h.WORK / "corpus23"
c1, c2, _ = esf.sub_cases(Corpus(C)); ids = [c1, c2]
def photo(): return [fx.vision_reply(c) for c in ids]
R = {}
with esf.servers(("A", "B", "A2"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    n = [20]
    def go(name, cands, extra=(), module="evals.run", dry=True, base=None, sampling="", cases=ids):
        n[0] += 1
        cfg = h.write_config(h.WORK / f"misc-{n[0]}.toml", base or s.A.url, *cands, sampling=sampling)
        before = h.run_dirs(C / "results"); mark = s.order.mark()
        args = ["--corpus", C, "--config", cfg, *h.case_args(cases), *extra] if module == "evals.run" else ["--config", cfg, *extra]
        if dry and "--dry-run" not in args: args.append("--dry-run")
        res = h.cli(module, *args); h.record(f"11-{n[0]-20:02d}", name, mask, [module, *args], res)
        seen = s.order.since(mark)
        return res, {"exit": res[0], "stdout": [mask(x) for x in res[1].splitlines()][:8], "stderr_last": mask(res[2].strip().splitlines()[-1]) if res[2].strip() else "",
                     "new_run_folders": len(h.run_dirs(C / "results")) - len(before), "POSTs": [(e[1], e[3]) for e in seen if e[2] == "POST"], "mark": mark}
    M = lambda **kw: {"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reasoning": "synthetic-reasoner", **kw}
    # accepted values (dry run is enough: load_config + guard)
    for name, kw in (("accept-thinking-true", {"vision_thinking": True}), ("accept-thinking-false-both", {"vision_thinking": False, "reasoning_thinking": False}),
                     ("accept-temperature-0", {"temperature": 0}), ("accept-temperature-2", {"temperature": 2}), ("accept-reading-format-v7-lines", {"reading_format": "v7-lines"})):
        res, r = go(name, [M(**kw)]); R[name] = {k: v for k, v in r.items() if k != "mark"}
    # SC-02.7: an own-format candidate named like a variant
    res, r = go("name-clash-X@spans", [{"name": "X", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}, {"name": "X@spans", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner", "reading_format": "spans"}], extra=["--formats", "spans"])
    R["name-clash"] = {k: v for k, v in r.items() if k != "mark"}
    # SC-02.8: one URL one provider across candidates (refused); same URL openai twice (accepted)
    res, r = go("one-url-two-providers-across-candidates", [M(name="P1"), {"name": "L2", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner", "reasoning_url": s.B.url}]); R["one-url-two-providers"] = {k: v for k, v in r.items() if k != "mark"}
    res, r = go("same-url-openai-twice-accepted", [M(name="P1"), M(name="P2")]); R["same-url-openai-twice"] = {k: v for k, v in r.items() if k != "mark"}
    # SC-02.6: only vision_url = B (default provider lmstudio): real run; B has no native API -> JIT, A is not emptied for it
    res, r = go("vision-url-only-default-provider-real-run", [{"name": "V", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "reasoning": "synthetic-reasoner"}], dry=False, cases=ids[:1])
    h.script(s.B, output=__import__("model_server").vision_answer(["Bottled Water 2.50"]))
    mark = r["mark"]
    bchat = [e for e in s.order.posts(mark, "B")]
    first_b = bchat[0][0] if bchat else None
    unload_before = [e for e in s.order.since(mark, "A") if e[3] == "/api/v1/models/unload" and first_b and e[0] < first_b]
    R["SC-02.6"] = {"exit": r["exit"], "B_chats": len(bchat), "unloads_on_A_before_first_B_chat": len(unload_before), "B_paths": sorted({(e[2], e[3]) for e in s.order.since(mark, "B")})}
    # SC-10: a real --compare-schema run: no P@no-schema variant
    h.script(s.A, by_schema={"document_transcription": photo() * 3}); h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 10)
    res, r = go("compare-schema-real-run", [{"name": "A", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}, M(name="P", reading_format="spotting")], extra=["--compare-schema"], dry=False)
    folder = h.newest_run(C / "results"); rj = json.loads((folder / "run.json").read_text())
    R["SC-10 real"] = {"exit": r["exit"], "variants": [c["name"] for c in rj["candidates"]]}
    # --known-good with an own spotting format: no image read, nothing sent to B
    res, r = go("known-good-with-own-spotting", [M(reading_format="spotting")], extra=["--known-good", "--capture-stages"], dry=False, cases=ids)
    folder = h.newest_run(C / "results"); rj = json.loads((folder / "run.json").read_text())
    ls = [json.loads(t) for t in (folder / "results.jsonl").read_text().splitlines()]
    R["known-good"] = {"exit": r["exit"], "B_chats": len(s.order.posts(r["mark"], "B")), "B_any_request": len(s.order.since(r["mark"], "B")), "variants": [c["name"] for c in rj["candidates"]], "stdout": r["stdout"][:4],
                       "formats_in_lines": sorted({(l["candidate"], l.get("reading_format")) for l in ls})}
    # --vision-only: a candidate on B spotting, no reasoning call
    h.script(s.A); h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 10)
    res, r = go("vision-only-mixed", [M(reading_format="spotting")], extra=["--vision-only", "--capture-stages"], dry=False)
    R["vision-only"] = {"exit": r["exit"], "B_chats": len(s.order.posts(r["mark"], "B")), "A_chats": len(s.order.posts(r["mark"], "A")), "stdout": r["stdout"][:4]}
    # FR-18: reasoning replay dry run with reasoning on B
    base = sorted(p for p in (C / "results").iterdir() if (p / "stages" / "v-%4D").exists() and not json.loads((p / "run.json").read_text()).get("replay_of"))[-1]
    s.B.state["models"] = ["paddle-ocr-vl", "paddle-reasoner"]
    rcfg = h.write_config(h.WORK / "misc-replay.toml", s.A.url, {"name": "rb", "reasoning": "paddle-reasoner", "reasoning_url": s.B.url, "reasoning_provider": "openai", "reasoning_thinking": False, "temperature": 0})
    args = ["--corpus", C, "--run", base.name, "--stage", "reasoning", "--config", rcfg, "--dry-run"]
    mark = s.order.mark(); before = h.tree(C)
    res = h.cli("evals.replay", *args); h.record("11-09", "replay-reasoning-dry-run", mask, ["evals.replay", *args], res)
    R["replay dry run"] = {"exit": res[0], "stdout": [mask(x) for x in res[1].splitlines()][:14], "POSTs": [e[3] for e in s.order.since(mark) if e[2] == "POST"], "wrote_nothing": h.tree(C) == before}
    # identity of an openai server that reports ftype and n_ctx (doc "Identity")
    s.B.state["model_meta"] = {"ftype": "MOSTLY_BF16", "n_ctx": 16384, "n_params": 958000000, "size": 1818000000}; s.B.state["models"] = ["paddle-ocr-vl"]
    h.script(s.A); h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 5)
    res, r = go("identity-with-ftype-and-n-ctx", [M(reading_format="spotting")], extra=["--vision-only"], dry=False, cases=ids[:1])
    folder = h.newest_run(C / "results"); iv = json.loads((folder / "run.json").read_text())["candidates"][0]["identity"]["vision"]
    R["doc Identity ftype/n_ctx"] = {k: iv[k] for k in ("quantization", "architecture", "context_length")} | {"reported_meta": iv.get("reported", {}).get("meta")}
h.write_json("11", "misc-cli-checks", R, mask)
print(json.dumps(R, indent=1, default=str)[:6500])
