import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil
from evals import report as R
W = Path("/tmp/hm-validation"); RP = W/"rp"
rep = [r for r in sorted((RP/"results").glob("*")) if json.loads((r/"run.json").read_text()).get("replay_of") and json.loads((r/"run.json").read_text()).get("stage") == "parser"][0]
seeded = RP/"results"/"20261213T000500000000Z-999999"; shutil.rmtree(seeded, ignore_errors=True); shutil.copytree(rep, seeded)
m = json.loads((seeded/"run.json").read_text()); m["run_id"] = seeded.name
m["candidates"][0]["vision"] = "C:/Users/someone/models/my secret vision.gguf"; m["candidates"][0]["reasoning"] = "has spaces and /slashes"
m["stage_versions"]["parser"] = "custom parser v9 /home/x"; (seeded/"run.json").write_text(json.dumps(m, indent=2))
for sj in seeded.glob("stages/*/*/*/stages.json"):
    d = json.loads(sj.read_text()); d["identity"]["vision"]["model"] = "C:/Users/someone/models/my secret vision.gguf"
    for u in d["units"]: u["transform"] = [7.123456, 0, 0, 7.123456, 31337.5, 24601.25]
    sj.write_text(json.dumps(d))
R.rebuild(Corpus(RP), seeded)
s = (seeded/"summary.json").read_text(); sd = json.loads(s)
try: R.check_summary(sd); ok = "PASS"
except Exception as e: ok = f"FAIL {e}"
res = {"check_summary": ok, "path-like text in summary": any(x in s for x in ("someone", "secret", "slashes", "custom parser", "/home/x")), "transform value in summary": any(x in s for x in ("7.123456", "31337", "24601")),
       "unlabelled count in summary": s.count("unlabelled"), "stage_versions": sd.get("stage_versions"), "candidate keys": list(sd["candidates"]), "vision label": sd["candidates"][list(sd["candidates"])[0]].get("vision")}
(EVID/"133-sc27-seeded-rebuild.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
