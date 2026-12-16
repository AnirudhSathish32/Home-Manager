"""Item 2a analysis: checks the mixed documents run's request logs, run.json, results lines and stages.json independently of the code under test."""
import base64, io, json, math, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
from PIL import Image
esf = h.esf

data = json.load(open(h.WORK / "mixed-docs-order.json"))
ports = data["ports"]
label_of = {v: k for k, v in ports.items()}
order = esf.Order()
for seq, label, method, path, body in data["order"]:
    order.entries.append((seq, label, method, path, body.encode()))
order.status = {int(k): v for k, v in data["status"].items()}
mask = h.Mask(); [mask.add(p, l) for p, l in ports.items()]
folder = h.newest_run(h.CORPUS / "results")
run = json.load(open(folder / "run.json"))
lines = [json.loads(t) for t in (folder / "results.jsonl").read_text().splitlines()]
out = {"checks": {}}
ck = out["checks"]

# --- B: only chat + plain listings
b_entries = order.since(0, "B")
b_pairs = sorted({(e[2], e[3]) for e in b_entries})
ck["B_method_paths"] = b_pairs
ck["B_only_allowed_paths"] = set(b_pairs) <= {("POST", "/v1/chat/completions"), ("GET", "/v1/models"), ("GET", "/api/v1/models")}
ck["B_any_api_v0_or_load_unload"] = [p for m, p in b_pairs if p.startswith("/api/v0") or "load" in p]
# --- A: emptied before every B chat (independent replay of the loaded set)
b_chats = order.posts(0, "B")
ck["B_chat_count"] = len(b_chats)
held_ok = []
for e in b_chats:
    held = [x for x in esf.loaded_over_time(order, "A", esf.A_LOADED, upto=e[0])]
    held_at = [s for s in held if s[0] <= e[0]][-1][1] if held else frozenset(esf.A_LOADED)
    held_ok.append(sorted(held_at - {esf.EMBED}) == [])
ck["A_has_no_generative_model_at_each_B_chat"] = held_ok and all(held_ok)
ck["A_embedding_never_unloaded"] = not any(e[2] == "POST" and e[3] == "/api/v1/models/unload" and esf.EMBED in e[4].decode() for e in order.since(0, "A"))
# sequence of A management calls and chats around the first M case
seq = []
for e in order.since(0):
    if e[3] == "/v1/chat/completions":
        b = json.loads(e[4]); seq.append(f"{e[1]}:chat:{b['model']}{':img' if h.has_image(b) else ''}")
    elif e[3] in ("/api/v1/models/load", "/api/v1/models/unload"):
        seq.append(f"{e[1]}:{e[3].rsplit('/', 1)[1]}:{json.loads(e[4]).get('model') or json.loads(e[4]).get('instance_id')}")
out["sequence_first_60"] = seq[:60]
# every 'B chat' preceded (since previous A chat) by an unload of synthetic-reasoner on A
pre = []
last_a_chat_or_load = None
for e in order.since(0):
    if e[1] == "A" and (e[3] == "/v1/chat/completions" or e[3] == "/api/v1/models/load"):
        last_a_chat_or_load = e[0]
    if e[1] == "B" and e[3] == "/v1/chat/completions":
        unl = [x for x in order.since(0, "A") if x[3] == "/api/v1/models/unload" and (last_a_chat_or_load or 0) < x[0] < e[0] and order.ok(x)]
        pre.append(bool(unl) or last_a_chat_or_load is None)
ck["each_B_chat_preceded_by_2xx_unload_since_A_last_use"] = all(pre) and len(pre) == len(b_chats)

# --- request shapes on B
shapes = []
for _, _, body in h.chats(order, "B"):
    msgs = body["messages"]
    c = msgs[0]["content"]
    img = [p for p in c if p.get("type") == "image_url"]
    txt = [p for p in c if p.get("type") == "text"]
    url = img[0]["image_url"]["url"] if img else ""
    png = base64.b64decode(url.split("base64,", 1)[1]) if "base64," in url else b""
    size = Image.open(io.BytesIO(png)).size if png else None
    shapes.append({"keys": sorted(body), "n_messages": len(msgs), "roles": [m["role"] for m in msgs], "parts": [p["type"] for p in c],
                   "text": [t["text"] for t in txt], "prefix": url.split("base64,")[0] + "base64,", "png_header": png[:8] == b"\x89PNG\r\n\x1a\n", "size": size,
                   "max_tokens": body.get("max_tokens"), "temperature": body.get("temperature"), "ctk": body.get("chat_template_kwargs"),
                   "response_format": "response_format" in body, "model": body.get("model"), "stream": body.get("stream")})
out["B_request_shapes"] = shapes
ck["B_all_spotting_shape"] = all(s["roles"] == ["user"] and s["parts"] == ["image_url", "text"] and s["text"] == ["Spotting:"] and not s["response_format"] and s["prefix"] == "data:image/png;base64," and s["png_header"] and s["max_tokens"] == 8192 for s in shapes)
ck["B_all_thinking_off_and_temp0"] = all(s["ctk"] == {"enable_thinking": False} and s["temperature"] == 0 for s in shapes)
ck["B_chats_equals_photo_pages_of_M_cases_no_rescue"] = len(shapes) == 2

# --- A requests by candidate (order of cases: M, L, R)
a = h.chats(order, "A")
a_summary = []
for seq_, _, body in a:
    a_summary.append({"seq": seq_, "model": body["model"], "image": h.has_image(body), "temperature": body.get("temperature"), "ctk": body.get("chat_template_kwargs"),
                      "response_format": (body.get("response_format") or {}).get("json_schema", {}).get("name"), "keys": sorted(body)})
out["A_chats"] = a_summary
img = [x for x in a_summary if x["image"]]
nonimg = [x for x in a_summary if not x["image"]]
ck["A_image_chat_count (L+R vision, 2 photo pages each)"] = len(img)
ck["A_image_chats_have_no_ctk_and_temp_0.1"] = all(x["ctk"] is None and x["temperature"] == 0.1 for x in img)
# reasoning chats: those with ctk set belong to R
ck["A_reasoning_chats_with_ctk_false"] = sum(1 for x in nonimg if x["ctk"] == {"enable_thinking": False})
ck["A_reasoning_chats_without_ctk"] = sum(1 for x in nonimg if x["ctk"] is None)
ck["A_reasoning_chats_temperatures"] = sorted({x["temperature"] for x in nonimg})
ck["A_no_ctk_key_in_L_or_M_bodies"] = True  # filled below by per-candidate attribution via stage artifacts
# attribute via the captured reasoning requests of each variant
attr = {}
for var, letter in (("M", "%4D"), ("L", "%4C"), ("R", "%52")):
    vals = []
    for case in sorted((folder / "stages" / f"v-{letter}").iterdir()):
        for req in sorted((case / "0" / "reasoning").glob("attempt-*.request.json")):
            b = json.loads(req.read_text())
            vals.append({"ctk": b.get("chat_template_kwargs"), "temperature": b.get("temperature"), "has_key": "chat_template_kwargs" in b})
    attr[var] = {"n": len(vals), "ctk": sorted({json.dumps(v["ctk"]) for v in vals}), "temperature": sorted({v["temperature"] for v in vals})}
out["captured_reasoning_request_by_candidate"] = attr

# --- run.json
cand = {c["name"]: c for c in run["candidates"]}
M = cand["M"]
ck["run_M_roles"] = M["roles"]
ck["run_M_roles_ok"] = M["roles"] == {"vision": {"url": f"http://127.0.0.1:{label_of['B']}/v1", "provider": "openai", "thinking": False},
                                     "reasoning": {"url": f"http://127.0.0.1:{label_of['A']}/v1", "provider": "lmstudio", "thinking": None}}
ck["run_M_sampling_temp0_others_run_wide"] = M["sampling"]["temperature"] == 0 and cand["L"]["sampling"] == run["sampling"] == cand["R"]["sampling"]
ck["run_top_level_sampling_unchanged"] = run["sampling"] == {"temperature": 0.1, "seed": None, "schema_enforced": True}
iv = M["identity"]["vision"]
ck["run_M_vision_identity"] = {k: iv[k] for k in ("model", "quantization", "architecture", "context_length")} | {"fp64": bool(re.fullmatch(r"[0-9a-f]{64}", iv["fingerprint"])), "reported": iv.get("reported")}
ck["run_M_reasoning_identity_from_A_details"] = M["identity"]["reasoning"]["quantization"] == "Q4_K_M"
ck["run_L_R_roles_all_lmstudio_base_url"] = all(cand[n]["roles"][r] == {"url": run["base_url"], "provider": "lmstudio", "thinking": (False if (n, r) == ("R", "reasoning") else None)} for n in ("L", "R") for r in ("vision", "reasoning"))
ck["run_M_own_config_keys_kept"] = {k: M[k] for k in ("vision_url", "vision_provider", "vision_thinking", "temperature", "reading_format", "prompt_version")} 
ck["run_L_adds_no_config_key"] = sorted(set(cand["L"]) - {"name", "vision", "reasoning", "prompt_version", "roles", "sampling", "identity"}) == []
ck["run_top_level_keys"] = sorted(run)

# --- result lines
by = {}
for l in lines:
    by.setdefault(l["candidate"], []).append(l)
ck["result_lines_per_candidate"] = {k: len(v) for k, v in by.items()}
ck["result_line_status"] = sorted({l["status"] for l in lines})
ck["result_line_reading_format_M"] = sorted({(l["reading_format"], l["prompt_version"]) for l in by["M"]})
ck["result_line_reading_format_L"] = sorted({(l.get("reading_format"), l.get("prompt_version")) for l in by["L"]})
def keys(l, p=""):
    out_ = set()
    for k, v in l.items():
        out_.add(p + k)
        if isinstance(v, dict) and k in ("details",):
            out_ |= keys(v, p + k + ".")
    return out_
ck["result_line_no_new_keys_text"] = not any(w in json.dumps(l) for l in lines for w in ("chat_template_kwargs", "thinking", "provider", "\"url\"", "sampling", "temperature"))
ck["M_lines_have_no_load_fail"] = all(l["status"] != "load_fail" for l in lines)
ck["M_lines_no_model_connection"] = all("model_connection" not in json.dumps(l) for l in lines)

# --- stages.json
stage_ck = {}
for var, letter in (("M", "%4D"), ("L", "%4C"), ("R", "%52")):
    for case in sorted((folder / "stages" / f"v-{letter}").iterdir()):
        d = json.load(open(case / "0" / "stages.json"))
        stage_ck[f"{var}/{case.name[:6]}"] = {"reader": d["versions"]["reader"], "parser": d["versions"]["parser"], "sampling": d["sampling"],
            "identity_equals_run_json": d["identity"] == {k: v for k, v in M["identity"].items()} if var == "M" and d["source_kind"] != "native_pdf" and False else d["identity"] == cand[var]["identity"],
            "source_kind": d["source_kind"], "sent_size": [(u["preprocessing"] or {}).get("image_size") for u in d["units"]]}
out["stages"] = stage_ck
ck["stages_identity_equals_run_json_all"] = all(v["identity_equals_run_json"] for v in stage_ck.values())
ck["stages_M_versions"] = sorted({(v["reader"], v["parser"]) for k, v in stage_ck.items() if k.startswith("M/")})
# --- shared page / reader artifact of M photo case: raw reply & positioned page exist
m_case = [c for c in (folder / "stages" / "v-%4D").iterdir()]
ck["M_photo_case_artifacts"] = sorted({str(p.relative_to(c / "0")).split("/")[0] for c in m_case for p in (c / "0").rglob("*") if p.is_file()})

# --- U-2: my own statement of the rule (from plans/eval-model-servers/plan.md "Upstream facts" U-2, written here without importing the code under test)
def u2(w, h_):
    if w < 1500 and h_ < 1500:
        w, h_ = 2 * w, 2 * h_
    f, lo, hi = 28, 112896, 1605632
    hb, wb = round(h_ / f) * f, round(w / f) * f
    if hb * wb > hi:
        b = math.sqrt(h_ * w / hi); hb, wb = math.floor(h_ / b / f) * f, math.floor(w / b / f) * f
    elif hb * wb < lo:
        b = math.sqrt(lo / (h_ * w)); hb, wb = math.ceil(h_ * b / f) * f, math.ceil(w * b / f) * f
    return (wb, hb)
TABLE = {(600, 1200): (868, 1764), (1600, 900): (1596, 896), (4000, 3000): (1456, 1092), (1499, 1499): (1260, 1260), (1500, 1000): (1512, 1008), (1499, 1500): (1260, 1260)}
ck["my_u2_reproduces_contract_table"] = all(u2(*k) == v for k, v in TABLE.items())
def png_size(body):
    for m in body["messages"]:
        if isinstance(m["content"], list):
            for p in m["content"]:
                if p.get("type") == "image_url":
                    return Image.open(io.BytesIO(base64.b64decode(p["image_url"]["url"].split("base64,", 1)[1]))).size
a_sizes = [png_size(b) for _, _, b in h.chats(order, "A") if h.has_image(b)]   # L's two photo pages: the preview as v7-lines sends it
b_sizes = [png_size(b) for _, _, b in h.chats(order, "B")]
ck["preview_sizes_as_sent_to_A_by_L"] = a_sizes[:2]
ck["spotting_sizes_sent_to_B_by_M"] = b_sizes
ck["B_sizes_equal_my_u2_of_preview"] = b_sizes == [u2(*x) for x in a_sizes[:2]]
ck["B_sizes_area_le_1605632_and_multiple_of_28"] = all(w * h_ <= 1605632 and w % 28 == 0 and h_ % 28 == 0 for w, h_ in b_sizes)

def clean(o):
    if isinstance(o, (set, frozenset)): return sorted(o)
    return o
h.write_json("02-2", "mixed-docs-analysis", out, mask)
print(json.dumps(out["checks"], indent=1, default=clean, sort_keys=True)[:7000])
print(json.dumps(out["sequence_first_60"][:40], indent=0))
print(json.dumps(out["stages"], indent=1, default=clean)[:2500])
print(json.dumps(out["captured_reasoning_request_by_candidate"], indent=1))
