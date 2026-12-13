import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil, re
from evals import report as R
from evals.corpus import Corpus
W = Path("/tmp/hm-validation"); E = W/"pdfe"; shutil.rmtree(E, ignore_errors=True)
src = Corpus(CORPUS); bank = fx.sub_ids(src)[2]
tgt = Corpus.create(E); fx.copy_case(src, bank, tgt); case_e, dropped = fx.make_pdf_e(src, bank)
# make_pdf_e writes into the source corpus (.runtime copy). Move that new case into the target and remove it from the shared corpus.
folder = src.case_folder("synthetic", case_e); shutil.copytree(folder, tgt.case_folder("synthetic", case_e)); shutil.rmtree(folder)
fx.mark_synthetic(tgt)
# the case with the dropped line is a modified copy of an aligned bank statement: its PDF lacks one printed line (truth.json still has it)
st = start(); st["by_schema"] = {}
cfg = str(TOOLS/"capture.toml")
rc, out = cli("130-capture-pdf-defect-corpus", "evals.run", "--corpus", str(E), "--config", cfg)
cap = sorted((E/"results").glob("*"))[-1]
rep = (cap/"report.md").read_text()
sect = rep.split("### Amount lines of text PDFs, counted at each boundary", 1)[1].split("###", 1)[0]
whr = rep.split("## Where to look", 1)[1].split("\n## ", 1)[0]
(EVID/"131-pdf-defect-boundary-and-where-to-look.txt").write_text("BOUNDARY TABLE\n" + fx.mask_ids(sect) + "\nWHERE TO LOOK\n" + fx.mask_ids(whr) + "\n")
print(fx.mask_ids(sect)); print(fx.mask_ids(whr)[:1500]); print("dropped line has digits (an amount)?", any(ch.isdigit() for ch in dropped), "| length", len(dropped))
# pdf replay on it
rc, out = cli("132-pdf-replay-on-defect-corpus", "evals.replay", "--corpus", str(E), "--run", cap.name, "--stage", "pdf")
stop()
# SC-27: seed path-like model id, spaces, transform values into a copy of a run's stages.json and rebuild
RP = W/"rp"; base = RP/"results"/"20261213T071541336557Z-962b1f"; seeded = RP/"results"/"20261213T000400000000Z-ffffff"; shutil.copytree(base, seeded)
m = json.loads((seeded/"run.json").read_text()); m["run_id"] = seeded.name; (seeded/"run.json").write_text(json.dumps(m, indent=2))
for sj in seeded.glob("stages/*/*/*/stages.json"):
    d = json.loads(sj.read_text()); d["identity"]["vision"]["model"] = "C:/Users/someone/models/my secret vision.gguf"; d["identity"]["reasoning"]["model"] = "has spaces and /slashes"
    for u in d["units"]: u["transform"] = [7.123456, 0.0, 0.0, 7.123456, 31337.5, 24601.25]; u["preprocessing"] = {"clockwise_rotation": 0, "image_size": [31337, 24601], "scale": 1.0}
    d["sampling"]["temperature"] = 0.314159; sj.write_text(json.dumps(d))
R.rebuild(Corpus(RP), seeded)   # the library function intake withdraw calls (no CLI exists for rebuild)
s = (seeded/"summary.json").read_text(); sd = json.loads(s)
try: R.check_summary(sd); ok = "PASS"
except Exception as e: ok = f"FAIL {e}"
res = {"check_summary": ok, "path-like id in summary": "someone" in s or "secret" in s or "spaces" in s, "transform value in summary": any(x in s for x in ("7.123456", "31337", "24601")), "'unlabelled' present": "unlabelled" in s,
       "stage_versions in summary": sd["candidates"]["synthetic"].get("stage_versions")}
(EVID/"133-sc27-seeded-rebuild.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
