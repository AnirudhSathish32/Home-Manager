import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
runs = sorted((CORPUS/"results").glob("*")); base = runs[0]; fmt = runs[1]
assert json.loads((base/"run.json").read_text())["repeat"] == 2
st = start(); st["by_schema"] = {}
log = {}
h0 = tree_hash(base); h0f = tree_hash(fmt)
def rep(label, run, stage, *extra):
    st["requests"].clear()
    rc, out = cli(label, "evals.replay", "--corpus", str(CORPUS), "--run", run.name, "--stage", stage, *extra)
    n = len(st["requests"]); log[label] = {"rc": rc, "requests": n}
    print(label, rc, "requests:", n, flush=True)
    return rc, out
def newest(): return sorted((CORPUS/"results").glob("*"))[-1]
made = {}
for stage in ("parser", "pdf", "shared_page", "engine", "handoff"):
    before = set((CORPUS/"results").glob("*"))
    before_files = tree_hash(CORPUS/"results")  # dry run must not change anything under results
    rep(f"50-replay-{stage}-dryrun", base, stage, "--dry-run")
    log[f"50-replay-{stage}-dryrun"]["results_unchanged"] = tree_hash(CORPUS/"results") == before_files
    rep(f"51-replay-{stage}", base, stage)
    made[stage] = newest()
    print(stage, "->", made[stage].name, "baseline hash same:", tree_hash(base) == h0)
log["baseline_hash_unchanged_after_all"] = tree_hash(base) == h0
# parser replay twice -> byte-equal artifacts
rep("52-replay-parser-again", base, "parser"); again = newest()
def stage_tree(run): return [(p, h) for p, h in fx.tree(run/"stages")]
log["parser_twice_stage_artifacts_byte_equal"] = stage_tree(made["parser"]) == stage_tree(again)
log["parser_twice_distinct_folders"] = made["parser"] != again
# replay of a replay: engine on the parser replay
st["requests"].clear()
rc, out = cli("53-replay-chain-engine-of-parser-replay", "evals.replay", "--corpus", str(CORPUS), "--run", made["parser"].name, "--stage", "engine"); chain = newest()
log["chain"] = {"rc": rc, "requests": len(st["requests"]), "replay_of": json.loads((chain/"run.json").read_text()).get("replay_of"), "expected_parent": made["parser"].name}
log["baseline_hash_unchanged_after_chain"] = tree_hash(base) == h0 and tree_hash(made["parser"]) == tree_hash(made["parser"])
# replay on the formats run (two variants), parser
rep("54-replay-parser-on-formats-run", fmt, "parser"); log["formats_run_baseline_unchanged"] = tree_hash(fmt) == h0f
json.dump({k: v for k, v in log.items()}, open(EVID/"55-replay-summary.json", "w"), indent=1)
print(json.dumps(log, indent=1))
stop()
