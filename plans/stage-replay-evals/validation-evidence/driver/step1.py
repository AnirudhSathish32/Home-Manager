import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
import vh, json
from vh import *
corpus = Corpus(CORPUS)
ids = picked(corpus)
json.dump(ids, open(TOOLS / "ids.json", "w"))
cfg = TOOLS / "capture.toml"; write_config(cfg, [("synthetic", "synthetic-vision", "synthetic-reasoning")])
write_config(TOOLS / "reasoning2.toml", [("r-one", None, "test-reasoning"), ("r-two", None, "reasoner")])
case_args = [x for i in ids for x in ("--case", i)]
st = start()
base = ["evals.run", "--corpus", str(CORPUS), "--config", str(cfg), *case_args]
# E2: dry run on a synthetic corpus WITHOUT a flag prints today's lines only; with flags prints capture report
for label, extra in (("01-dryrun-noflag", ["--dry-run"]), ("02-dryrun-capture-stages", ["--dry-run", "--capture-stages"]),
                     ("03-dryrun-vision-only", ["--dry-run", "--vision-only"])):
    rc, out = cli(label, *base, *extra); print(label, rc, len(st["requests"]))
print("results folders after dry runs:", (CORPUS / "results").exists())
stop()
