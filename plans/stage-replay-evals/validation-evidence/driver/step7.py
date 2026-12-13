import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
ids = json.load(open(TOOLS/"ids.json")); case = ids[0]
with fx.recording_model() as st:
    port = int(st["config"].base_url.rsplit(":", 1)[1].split("/")[0])
    cfg = TOOLS/"capture-rec.toml"
    cfg.write_text(f'[server]\nbase_url = "http://127.0.0.1:{port}/v1"\n[run]\ncase_timeout_seconds = 120\n[[candidate]]\nname = "synthetic"\nvision = "synthetic-vision"\nreasoning = "synthetic-reasoning"\n')
    st["by_schema"] = {"document_transcription": [fx.vision_reply(case)]}
    rc, out = cli("70-capture-one-case-recording-server", "evals.run", "--corpus", str(CORPUS), "--config", str(cfg), "--case", case)
    posts = [raw for path, raw in st["raw_requests"] if path.endswith("/chat/completions")]
run = sorted((CORPUS/"results").glob("*"))[-1]
folder = run/"stages"/"v-synthetic"/case/"0"/"reasoning"
files = sorted(folder.glob("attempt-*.request.json"), key=lambda p: int(p.name.split("-")[1].split(".")[0]))
# the first POST is the vision call (image); the reasoning attempts follow
reasoning_posts = [p for p in posts if b"image_url" not in p]
res = {"rc": rc, "chat_posts": len(posts), "vision_posts": len(posts) - len(reasoning_posts), "reasoning_posts": len(reasoning_posts), "stored_request_files": len(files),
       "byte_equal_each": [f.read_bytes() == b for f, b in zip(files, reasoning_posts)], "counts_match": len(files) == len(reasoning_posts)}
res["replies_files"] = sorted(p.name for p in folder.glob("*.reply.txt"))
(EVID/"71-reasoning-request-bytes.json").write_text(json.dumps(res, indent=1) + "\n"); print(json.dumps(res, indent=1))
