"""Item 2 (U-2): the six sizes of the contract's table through the real reader (models.vision.transcribe in reading_format("spotting")) against fake B.
This is a direct call of the reader, not a CLI: the eval CLIs prepare every photo to a preview of at most ~1000 px, so the table's larger inputs cannot arise through them."""
import base64, hashlib, io, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
from PIL import Image
esf = h.esf
from home_manager.models.vision import VisionConfig, reading_format, transcribe

TABLE = {(600, 1200): (868, 1764), (1600, 900): (1596, 896), (4000, 3000): (1456, 1092), (1499, 1499): (1260, 1260), (1500, 1000): (1512, 1008), (1499, 1500): (1260, 1260)}
work = h.WORK / "u2"; work.mkdir(exist_ok=True)
res = {}
with esf.servers(("B",)) as s:
    for size, want in TABLE.items():
        path = work / f"{size[0]}x{size[1]}.png"
        Image.new("RGB", size, "white").save(path)
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        h.script(s.B, raw_outputs=[esf.spotting_answer(esf.TWO_ROWS)])
        cfg = VisionConfig(base_url=s.B.url, model="paddle-ocr-vl")
        with reading_format("spotting"):
            reading = transcribe(cfg, path)
        [req] = s.B.state["requests"]
        part = [p for p in req["messages"][0]["content"] if p["type"] == "image_url"][0]["image_url"]["url"]
        sent = Image.open(io.BytesIO(base64.b64decode(part.split("base64,", 1)[1]))).size
        res[f"{size[0]}x{size[1]}"] = {"expected": want, "sent": sent, "ok": tuple(sent) == want, "prefix": part.split("base64,")[0] + "base64,", "keys": sorted(req),
            "messages": [(m["role"], [p["type"] if isinstance(p, dict) else "str" for p in m["content"]]) for m in req["messages"]],
            "text": [p["text"] for p in req["messages"][0]["content"] if p["type"] == "text"], "input_file_unchanged": hashlib.sha256(path.read_bytes()).hexdigest() == before,
            "lines": [t for t, _ in reading.lines], "format": reading.format}
h.write_json("02-6", "u2-table-direct-reader", res)
print(json.dumps(res, indent=1, default=str))
