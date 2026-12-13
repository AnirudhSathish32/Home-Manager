import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil
W = Path("/tmp/hm-validation"); RP = W/"rp"
base = RP/"results"/"20261213T071541336557Z-962b1f"
mod = RP/"results"/"20261213T000300000000Z-dddddd"; shutil.copytree(base, mod)
m = json.loads((mod/"run.json").read_text()); m["run_id"] = mod.name; (mod/"run.json").write_text(json.dumps(m, indent=2))
sp = sorted(mod.glob("stages/v-synthetic/*/0/shared_page/page-1.json"))
sp[0].unlink(); d = json.loads(sp[1].read_text()); d["app"]["version"] = 99; sp[1].write_text(json.dumps(d))
st = start(); st["by_schema"] = {}
rc, out = cli("92b-engine-replay-missing-1-incompatible-1", "evals.replay", "--corpus", str(RP), "--run", mod.name, "--stage", "engine")
print(rc, len(st["requests"])); stop()
new = sorted((RP/"results").glob("*"))[-1]
lines = [l for l in (new/"report.md").read_text().splitlines() if "incompatible" in l.lower() or "missing" in l.lower() or "Not scored" in l]
(EVID/"92b-engine-replay-excerpt.txt").write_text("\n".join(lines)[:5000] + "\n")
s = json.loads((new/"summary.json").read_text()); print(json.dumps(s["candidates"]["synthetic"].get("stages", {}), indent=0)[:600])
