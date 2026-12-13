import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
corpus = Corpus(CORPUS); ids = json.load(open(TOOLS / "ids.json"))
cfg = str(TOOLS / "capture.toml"); case_args = [x for i in ids for x in ("--case", i)]
st = start()
base = ["evals.run", "--corpus", str(CORPUS), "--config", cfg, *case_args]
photos = [c.id for c in fx.photo_cases(corpus, ids)]
def reset(**by):
    st["by_schema"] = by; st["requests"].clear()
# C1: plain run on the synthetic corpus (no flag), repeat 2
reset(document_transcription=fx.stub_outputs(corpus, ids, repeat=2))
rc, out = cli("10-capture-plain-repeat2", *base, "--repeat", "2"); print("C1", rc, len(st["requests"]), flush=True)
json.dump({"requests_total": len(st["requests"]), "with_image": sum(1 for r in st["requests"] if "image_url" in json.dumps(r))}, open(EVID/"10-capture-plain-repeat2.requests.json","w"))
# C2: formats v7-lines,spans
reset(document_transcription=fx.stub_outputs(corpus, ids), document_text_spans=[fx.spans_reply(i) for i in photos])
rc, out = cli("11-capture-formats", *base, "--formats", "v7-lines,spans"); print("C2", rc, len(st["requests"]), flush=True)
# C3: vision-only
reset(document_transcription=fx.stub_outputs(corpus, ids))
rc, out = cli("12-capture-vision-only", *base, "--vision-only"); print("C3", rc, len(st["requests"]), "chat requests w/o image:", sum(1 for r in st["requests"] if "image_url" not in json.dumps(r)), flush=True)
# C4: known-good
reset()
rc, out = cli("13-capture-known-good", *base, "--known-good"); print("C4", rc, len(st["requests"]), "with image:", sum(1 for r in st["requests"] if "image_url" in json.dumps(r)), flush=True)
stop()
for r in sorted((CORPUS/"results").glob("*")): print(r.name)
