"""Extra: spotting on an LM Studio role (no openai role anywhere): nothing is emptied, ctk true is sent on 'any provider', identity comes from LM Studio's details."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf, fx = h.esf, h.fx
from evals.corpus import Corpus
C = h.WORK / "corpus23"
c1, c2, _ = esf.sub_cases(Corpus(C)); ids = [c1, c2]
with esf.servers(("A",)) as s:
    mask = h.Mask(s)
    cfg = h.write_config(h.WORK / "s13.toml", s.A.url, {"name": "S", "vision": "synthetic-vision", "reading_format": "spotting", "vision_thinking": True, "reasoning": "synthetic-reasoner"})
    h.script(s.A, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)] * 2)
    args = ["--corpus", C, "--config", cfg, *h.case_args(ids), "--vision-only"]
    res = h.cli("evals.run", *args); h.record("13-1", "spotting-on-lmstudio-vision-only", mask, ["evals.run", *args], res)
    folder = h.newest_run(C / "results"); rj = json.loads((folder / "run.json").read_text())["candidates"][0]
    chats = h.chats(s.order)
    img = [b for _, _, b in chats if h.has_image(b)]
    out = {"exit": res[0], "image_chats": len(img), "ctk_true_on_all": all(b.get("chat_template_kwargs") == {"enable_thinking": True} for b in img),
           "spotting_shape": all([p["type"] for p in b["messages"][0]["content"]] == ["image_url", "text"] and "response_format" not in b for b in img),
           "unloads_on_A": [(e[3], json.loads(e[4])) for e in s.order.since(0, "A") if e[3] == "/api/v1/models/unload"],
           "roles": rj["roles"], "identity_vision": {k: v for k, v in rj["identity"]["vision"].items() if k != "fingerprint"}}
    h.write_json("13", "spotting-on-lmstudio", out, mask)
    print(json.dumps(out, indent=1))
