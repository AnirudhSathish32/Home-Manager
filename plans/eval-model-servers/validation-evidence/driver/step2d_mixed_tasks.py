"""Item 2b: the task run `transcription,receipt_layout` on the same mixed config (M on fake B spotting, L, R on fake A)."""
import base64, io, json, math, re, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
from PIL import Image
esf = h.esf
from evals.tasks import TASKS
from model_server import vision_answer

def task_replies():
    t = TASKS["transcription"].cases()[0]; l = TASKS["receipt_layout"].cases()[0]; rows = l["expected"]["rows"]
    return [vision_answer(t["expected"]["text"].split("\n")), vision_answer([" ".join(c["text"] for c in r["cells"]) for r in rows], [r["indent"] for r in rows])]

out = h.WORK / "mixed-tasks-out"
if out.exists(): shutil.rmtree(out)
with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    cfg = h.write_config(h.WORK / "mixed-tasks.toml", s.A.url,
        {"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "vision_thinking": False,
         "reading_format": "spotting", "temperature": 0, "reasoning": "synthetic-reasoner"},
        {"name": "L", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"},
        {"name": "R", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner", "reasoning_thinking": False},
        sampling="temperature = 0.1")
    h.script(s.A, by_schema={"document_transcription": task_replies() * 2})
    h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 40)
    args = ["--config", cfg, "--tasks", "transcription,receipt_layout", "--limit", "1", "--out", out]
    res = h.cli("evals.tasks", *args)
    h.record("02-4", "tasks-mixed-run", mask, ["evals.tasks", *args], res)
    print(res[0], res[1][-1200:], res[2][-600:])
    folder = h.newest_run(out)
    run = json.load(open(folder / "run.json"))
    lines = [json.loads(t) for t in (folder / "results.jsonl").read_text().splitlines()]
    order = s.order
    ck = {}
    b_pairs = sorted({(e[2], e[3]) for e in order.since(0, "B")})
    ck["B_method_paths"] = b_pairs
    ck["B_only_allowed"] = set(b_pairs) <= {("POST", "/v1/chat/completions"), ("GET", "/v1/models"), ("GET", "/api/v1/models")}
    b_chats = order.posts(0, "B")
    ck["B_chat_count"] = len(b_chats)
    ok = []
    for e in b_chats:
        held = esf.loaded_over_time(order, "A", esf.A_LOADED, upto=e[0])
        ok.append([x for x in held if x[0] <= e[0]][-1][1] - {esf.EMBED} == frozenset())
    ck["A_has_no_generative_model_at_each_B_chat"] = all(ok) and bool(ok)
    shapes = []
    for _, _, b in h.chats(order, "B"):
        c = b["messages"][0]["content"]
        shapes.append({"roles": [m["role"] for m in b["messages"]], "parts": [p["type"] for p in c], "text": [p["text"] for p in c if p["type"] == "text"],
                       "rf": "response_format" in b, "ctk": b.get("chat_template_kwargs"), "temperature": b.get("temperature"), "max_tokens": b.get("max_tokens"),
                       "size": Image.open(io.BytesIO(base64.b64decode([p for p in c if p["type"] == "image_url"][0]["image_url"]["url"].split("base64,", 1)[1]))).size})
    ck["B_request_shapes"] = shapes
    ck["B_all_spotting_thinking_off_temp0"] = all(x["roles"] == ["user"] and x["parts"] == ["image_url", "text"] and x["text"] == ["Spotting:"] and not x["rf"]
                                                    and x["ctk"] == {"enable_thinking": False} and x["temperature"] == 0 and x["max_tokens"] == 8192 for x in shapes)
    a_img = []
    for _, _, b in h.chats(order, "A"):
        if h.has_image(b):
            c = [m for m in b["messages"] if isinstance(m["content"], list)][0]["content"]
            a_img.append({"ctk": b.get("chat_template_kwargs"), "temperature": b.get("temperature"),
                          "size": Image.open(io.BytesIO(base64.b64decode([p for p in c if p["type"] == "image_url"][0]["image_url"]["url"].split("base64,", 1)[1]))).size})
    ck["A_image_chats"] = a_img
    ck["A_image_chats_no_ctk_temp_0.1"] = all(x["ctk"] is None and x["temperature"] == 0.1 for x in a_img)
    def u2(w, h_):
        if w < 1500 and h_ < 1500: w, h_ = 2 * w, 2 * h_
        f, lo, hi = 28, 112896, 1605632
        hb, wb = round(h_ / f) * f, round(w / f) * f
        if hb * wb > hi:
            b = math.sqrt(h_ * w / hi); hb, wb = math.floor(h_ / b / f) * f, math.floor(w / b / f) * f
        elif hb * wb < lo:
            b = math.sqrt(lo / (h_ * w)); hb, wb = math.ceil(h_ * b / f) * f, math.ceil(w * b / f) * f
        return (wb, hb)
    # L and R each sent 2 images (transcription, receipt_layout); the preview sizes are those of the first 2
    ck["B_sizes_equal_my_u2_of_preview"] = [tuple(x["size"]) for x in shapes] == [u2(*x["size"]) for x in a_img[:2]]
    ck["roles_M"] = [c for c in run["candidates"] if c["name"] == "M"][0]["roles"]
    ck["sampling_M"] = [c for c in run["candidates"] if c["name"] == "M"][0]["sampling"]
    ck["identity_M_vision"] = {k: v for k, v in [c for c in run["candidates"] if c["name"] == "M"][0]["identity"]["vision"].items() if k != "fingerprint"}
    ck["identity_M_reasoning_is_absent_or"] = sorted([c for c in run["candidates"] if c["name"] == "M"][0]["identity"])
    ck["line_keys_equal_across_candidates"] = len({tuple(sorted(l)) for l in lines}) == 1
    ck["line_status"] = sorted({(l["candidate"], l["task"], l["status"], l.get("reading_format")) for l in lines})
    ck["no_new_text_in_lines"] = not any(w in json.dumps(l) for l in lines for w in ("chat_template_kwargs", "thinking", "provider", "sampling"))
    ck["run_top_level_keys"] = sorted(run)
    ck["receipt_layout_M_grades"] = [l["grades"] for l in lines if l["candidate"] == "M" and l["task"] == "receipt_layout"]
    ck["files"] = sorted(p.name for p in folder.iterdir())
    h.write_json("02-5", "mixed-tasks-analysis", ck, mask)
    print(json.dumps(ck, indent=1, default=str)[:6000])
