"""SC-07 (judge keeps the run temperature, candidate temperature on its own requests; task suite --judge) and SC-13 (spotting reply failures) through the CLIs."""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.tasks import TASKS
from model_server import vision_answer

R = {}
ids = h.sub_ids()
DESCRIBE = TASKS["describe"].cases()[0]
JUDGE_REPLY = {"score": 4, "reason": "Specific.", "cited_span": "Groceries"}
def describe_reply():
    return {"description": "Groceries", "category": "groceries", "recurrence": None, "item_categories": ["groceries"] * len(DESCRIBE["input"]["items"])}
def lines_of(folder): return [json.loads(t) for t in (Path(folder) / "results.jsonl").read_text().splitlines()]

# ---------------------------------------------------------------- SC-07 judge
with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    cfg = h.write_config(h.WORK / "judge.toml", s.A.url,
        {"name": "P0", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting", "temperature": 0, "reasoning": "synthetic-reasoner"},
        {"name": "L", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}, sampling="temperature = 0.1")
    t = TASKS["transcription"].cases()[0]
    h.script(s.A, outputs=[describe_reply(), describe_reply()], by_schema={"document_transcription": [vision_answer(t["expected"]["text"].split("\n"))], "judge_verdict": [JUDGE_REPLY, JUDGE_REPLY]})
    h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 5)
    out = h.WORK / "judge-out"
    if out.exists(): shutil.rmtree(out)
    args = ["--config", cfg, "--tasks", "transcription,describe", "--limit", "1", "--judge", "synthetic-judge", "--out", out]
    res = h.cli("evals.tasks", *args)
    h.record("06-1", "tasks-judge-run", mask, ["evals.tasks", *args], res)
    folder = h.newest_run(out)
    chats = h.chats(s.order)
    judge = [(lab, b["temperature"]) for _, lab, b in chats if b["model"] == "synthetic-judge"]
    by_cand = {}
    for _, lab, b in chats:
        if b["model"] != "synthetic-judge":
            by_cand.setdefault(f"{lab}:{'img' if h.has_image(b) else 'text'}", set()).add(b["temperature"])
    jl = (folder / "judge" / "synthetic-judge.jsonl")
    run = json.loads((folder / "run.json").read_text())
    R["SC-07-judge"] = {"exit": res[0], "judge_chats_(server,temp)": judge, "temps_by_server_kind": {k: sorted(v) for k, v in by_cand.items()},
        "judge_lines": [(json.loads(x)["candidate"], json.loads(x)["task"], isinstance(json.loads(x)["score"], (int, float))) for x in jl.read_text().splitlines()] if jl.exists() else None,
        "run_json_sampling": {c["name"]: c["sampling"] for c in run["candidates"]}, "top_sampling": run["sampling"]}

# ---------------------------------------------------------------- SC-13 reply failures through the documents run
fails = {
    "blank": "   ",
    "no-loc": "PRIVATE-NOLOC-1 Bottled Water 2.50",
    "only-blank": esf.spotting_answer([(" \r\n ", [50, 100, 400, 100, 400, 130, 50, 130])]),
    "begin-end": "PRIVATE-BEGINEND-2 Bottled Water 2.50<|LOC_BEGIN|><|LOC_END|>",
    "markers-only": "<|LOC_BEGIN|><|LOC_END|><|TEXT_START|><|TEXT_END|></s>",
}
R["SC-13"] = {}
with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    cfg = h.write_config(h.WORK / "fail.toml", s.A.url, {"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting",
                                                           "reasoning": "synthetic-reasoner"})
    for n, (name, reply) in enumerate(fails.items(), 2):
        h.script(s.A); h.script(s.B, raw_outputs=[reply] * 6)
        mark = s.order.mark()
        args = ["--corpus", h.CORPUS, "--config", cfg, "--case", ids[0]]
        res = h.cli("evals.run", *args)
        h.record(f"06-{n}", f"spotting-reply-{name}", mask, ["evals.run", *args], res)
        folder = h.newest_run(h.CORPUS / "results")
        l = lines_of(folder)[0]
        blob = json.dumps(l)
        R["SC-13"][name] = {"exit": res[0], "status": l["status"], "failure": l["details"].get("failure"), "error": mask(str(l["details"].get("error")))[:200],
                           "B_chats": len(s.order.posts(mark, "B")), "A_chats": len(s.order.posts(mark, "A")),
                           "reply_text_in_line": any(w in blob for w in ("PRIVATE-NOLOC-1", "PRIVATE-BEGINEND-2", "Bottled Water")),
                           "reply_text_in_terminal": any(w in res[1] + res[2] for w in ("PRIVATE-NOLOC-1", "PRIVATE-BEGINEND-2")),
                           "B_bodies_no_response_format": all("response_format" not in json.loads(e[4]) for e in s.order.posts(mark, "B")),
                           "B_max_tokens": [json.loads(e[4])["max_tokens"] for e in s.order.posts(mark, "B")]}
h.write_json("06", "judge-and-reply-failures", R, mask)
print(json.dumps(R, indent=1, default=str)[:5000])
