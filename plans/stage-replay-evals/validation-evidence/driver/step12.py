import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil, re
W = Path("/tmp/hm-validation"); P = W/"priv"; shutil.rmtree(P, ignore_errors=True)
ids = json.load(open(TOOLS/"ids.json")); src = Corpus(CORPUS)
use = [ids[0], ids[2], ids[5]]
P.mkdir(); (P/"corpus.json").write_text(json.dumps({"format": "home-manager-corpus/1", "bundles": [], "withdrawn": []}))
for cid in use:
    dst = P/"donors"/"donor-p"/"cases"/cid; shutil.copytree(src.case(cid).folder, dst); (dst/"truth.json").unlink(missing_ok=True)
    info = json.loads((dst/"case.json").read_text()); info["donor"] = "donor-p"; (dst/"case.json").write_text(json.dumps(info, indent=2))
photos = sorted(c for c in use if c in {x.id for x in fx.photo_cases(src)})
markers = []; replies = []
for cid in photos:
    marked, mk = fx.seed_marked(cid, fx.truth_lines(cid)); markers += mk; replies.append(fx.vision_reply(cid, marked))
st = start(); st["by_schema"] = {"document_transcription": replies}
cfg = str(TOOLS/"capture.toml"); case_args = [x for c in use for x in ("--case", c)]
rc1, o1 = cli("120-private-capture-seeded-markers", "evals.run", "--corpus", str(P), "--config", cfg, *case_args, "--capture-stages", save=False)
cap = sorted((P/"results").glob("*"))[-1]
rc2, o2 = cli("121-private-replay-engine", "evals.replay", "--corpus", str(P), "--run", cap.name, "--stage", "engine", "--private", save=False)
rc3, o3 = cli("122-private-replay-reasoning", "evals.replay", "--corpus", str(P), "--run", cap.name, "--stage", "reasoning", "--config", str(TOOLS/"reasoning2.toml"), "--private", save=False)
stop()
runs = sorted((P/"results").glob("*"))
def count(data): return sum(1 for m in markers if m in data)
res = {"markers_seeded": len(markers), "rcs": [rc1, rc2, rc3],
       "markers_in_terminal_output(capture,replay,reasoning replay)": [count(o1), count(o2), count(o3)],
       "case_ids_in_terminal_output": [sum(1 for c in use if c in o) for o in (o1, o2, o3)],
       "markers_in_reader_artifacts_of_capture(expected>0, private)": sum(count(p.read_text(errors='ignore')) for p in (cap/'stages').rglob('*.txt')),
       "per_run": {}}
for r in runs:
    d = {}
    for name in ("summary.json", "run.json"): d[name + " markers"] = count((r/name).read_text())
    d["stages.json markers"] = sum(count(p.read_text()) for p in (r/"stages").rglob("stages.json"))
    d["summary.json case ids"] = sum(1 for c in use if c in (r/"summary.json").read_text())
    res["per_run"][r.name[-6:]] = d
lines = (o1 + "\n--\n" + o2 + "\n--\n" + o3)
(EVID/"123-private-terminal-output-after-masking.txt").write_text(fx.mask_ids(lines) + "\n")
(EVID/"123-private-seeded-marker-scan.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
# print the new, non-legacy terminal lines of the capture and replays (not the per-case progress lines)
print("\n".join(l for l in lines.splitlines() if not re.match(r"^\[\d+/\d+\]", l) and not l.startswith("ledger") and not l.startswith("  File") and not l.startswith("    "))[:2500])
