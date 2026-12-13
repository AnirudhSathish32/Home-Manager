import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil
W = Path("/tmp/hm-validation"); ids = json.load(open(TOOLS/"ids.json")); src = Corpus(CORPUS)
shutil.copytree(W/"unmarked", W/"unmarked2", ignore=shutil.ignore_patterns("results"), symlinks=True)
cfg = str(TOOLS/"capture.toml"); case_args = [x for i in ids for x in ("--case", i)]
st = start(); st["by_schema"] = {"document_transcription": fx.stub_outputs(src, ids)}
env = dict(os.environ, PYTHONPATH=f"{W/'start'}:{W/'start'/'src'}", PYTHONHASHSEED="0")
p = subprocess.run([PY, "-m", "evals.run", "--corpus", str(W/"unmarked2"), "--config", cfg, *case_args], capture_output=True, text=True, cwd=W/"start", env=env)
print("start-head run rc", p.returncode, p.stderr[-300:] if p.returncode else "")
stop()
old = sorted((W/"unmarked2"/"results").glob("*"))[-1]
new_noflag = [r for r in sorted((W/"unmarked"/"results").glob("*")) if not (r/"stages").exists() and not json.loads((r/"run.json").read_text()).get("replay_of")][0]
seen = {}
a = fx.strip_lines((old/"results.jsonl").read_text(), seen); b = fx.strip_lines((new_noflag/"results.jsonl").read_text(), seen)
sa = fx.strip_summary((old/"summary.json").read_text(), seen); sb = fx.strip_summary((new_noflag/"summary.json").read_text(), seen)
ra = fx.mask_report((old/"report.md").read_text(), seen); rb = fx.mask_report((new_noflag/"report.md").read_text(), seen)
# the old and new code differ in `git` revision (stripped) only; the run.json may differ by new keys
res = {"start_head_files": sorted(p.name for p in old.iterdir()), "head_nocapture_files": sorted(p.name for p in new_noflag.iterdir()),
       "results.jsonl stripped equal (START_HEAD d20e91e vs HEAD, same corpus, same stub, no flag)": a == b, "n lines": len(a),
       "summary.json stripped equal": sa == sb, "report.md masked equal": ra == rb,
       "stdout of old run (masked) equals new": None}
(EVID/"151-start-head-vs-head-nocapture.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
import difflib
if ra != rb: print("\n".join(list(difflib.unified_diff(ra.splitlines(), rb.splitlines(), lineterm=""))[:20]))
