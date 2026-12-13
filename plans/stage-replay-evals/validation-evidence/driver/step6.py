import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
runs = sorted((CORPUS/"results").glob("*")); base = runs[0]; h0 = tree_hash(base)
cfg2 = str(TOOLS/"reasoning2.toml")
st = start(); st["by_schema"] = {}
log = {}
st["requests"].clear()
rc, out = cli("60-replay-reasoning-dryrun", "evals.replay", "--corpus", str(CORPUS), "--run", base.name, "--stage", "reasoning", "--config", cfg2, "--dry-run")
log["dryrun"] = {"rc": rc, "requests": len(st["requests"])}
rc, out = cli("61-replay-reasoning", "evals.replay", "--corpus", str(CORPUS), "--run", base.name, "--stage", "reasoning", "--config", cfg2)
reqs = st["requests"]
log["reasoning"] = {"rc": rc, "requests": len(reqs), "models": sorted({r.get("model") for r in reqs}), "with_image": sum(1 for r in reqs if "image_url" in json.dumps(r))}
new = sorted((CORPUS/"results").glob("*"))[-1]
log["new_run"] = new.name; log["baseline_unchanged"] = tree_hash(base) == h0
log["variants_in_replay"] = sorted(p.name for p in (new/"stages").glob("*"))
json.dump(log, open(EVID/"62-reasoning-replay-summary.json", "w"), indent=1); print(json.dumps(log, indent=1))
stop()
# no-config refusal
rc, out = cli("63-replay-reasoning-no-config", "evals.replay", "--corpus", str(CORPUS), "--run", base.name, "--stage", "reasoning"); print("noconfig rc", rc)
# vision candidate in config → ?
write_config(TOOLS/"reasoning-with-vision.toml", [("v", "synthetic-vision", "test-reasoning")])
